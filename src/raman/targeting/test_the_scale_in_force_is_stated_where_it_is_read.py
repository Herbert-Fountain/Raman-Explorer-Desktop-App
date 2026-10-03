"""The scale in force has to be stated where the operator is LOOKING, and every µm size has to be
converted at it — including the ones the 2026-09-23 build left behind.

That build made a landmark fit's pixel size persist and made the app shout when it disagrees with the
image's own scale by more than 10%. An adversarial pass over it, driven through the real ``TargetingWindow``
on 2026-09-23, found three places where the statement or the conversion is still the old one:

1. **The disagreement is never re-stated when the IMAGE scale changes under a standing fit.**
   ``_restate_scale_in_force`` was called only from ``_refresh_fit_accuracy``, i.e. only on a landmark
   edit. In the operator's own order — calibrate first, pick the imaging objective after — the
   disagreement comes into EXISTENCE on the objective pick, and measured three times in the real window
   the log stayed empty and the fit readout stayed green while a +81% disagreement stood.

2. **The most prominent pixel-size statement kept naming the superseded scale.** The green label under
   the bright field read "Scale: 0.7549 µm/px (10x (0.3), Keyence objective)" with no qualifier while
   every area and the debris cutoff were using the fit's 1.3700 — and the truthful sentence sat 700 px
   lower, below the fold, at the bottom of the Slide Wells group.

3. **The cell diameter the operator types in µm was converted at the hidden pixel-size WIDGET**, whose
   shipped placeholder is 0.363. With a 1.3700 µm/px fit standing, typing 20 µm asked Cellpose for 26 px
   = 35.6 µm — a 1.81x error in the size that decides which objects are found at all — while the same
   feature's own well-slide default (``_offer_well_slide_diameter``) already converted at
   ``measurement_scale``. One feature, two scales, depending on who typed the number.

And one more the data-integrity pass found: a well whose STORED debris verdicts were judged at a
different µm/px than the one now in force was not told so. On Herb's A5 the operator is saved by
coincidence — the verdicts' scale happens to be the image scale, so the fit-vs-image warning covers it —
but change the image scale instead and the same mismatch is completely silent, while
``targeting_gating`` refuses a second Remove Debris while records exist, so the stale verdicts stand.

Every test states its CONTROL first. The fit standing in them is 1.37 µm/px, distinct from the wells'
0.8, the objective's 0.754884 and the placeholder's 0.363, and from every ratio between them.
"""
import types

import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.imaging import image_scale as _iscale
from raman.targeting.test_a_landmark_fit_records_its_measured_scale import _place_a_fit
from raman.targeting.test_opening_a_slide_cut_well import _real_window, _ws_pixels

_FIT = 1.37
_PLACEHOLDER = _iscale.PIXEL_SIZE_DEFAULT_UM          # 0.363
_OBJECTIVE_10X = 0.754884                             # the Keyence 10x sheet's 7.54884/10


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def bare(_app, tmp_path, monkeypatch):
    """One image in the REAL window with NO scale of its own and no objective picked — the state a
    Keyence export that carries no scale tag actually arrives in."""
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
    assert tw._state.get("image_um_per_px") is None, "control: this image carries no scale of its own"
    return types.SimpleNamespace(tw=tw, tmp=tmp_path)


def _pick_10x(tw):
    """The operator's gesture: choose the 10x objective in the imaging-objective box."""
    combo = tw._imaging_obj_combo
    for i in range(combo.count()):
        if combo.itemData(i) and abs(float(combo.itemData(i)) - 10.0) < 1e-9:
            combo.setCurrentIndex(i)
            break
    else:                                                # pragma: no cover - the box always has 10x
        pytest.fail(f"no 10x in the objective box: {[combo.itemText(i) for i in range(combo.count())]}")
    tw._on_imaging_scale_changed()
    assert tw._state["image_um_per_px"] == pytest.approx(_OBJECTIVE_10X, rel=1e-6), (
        "control: the objective pick did not reach the image scale")
    # The pick reaches the hidden pixel-size widget too, which the objective path now does through
    # _show_image_scale rather than by itself. Pinned HERE, on a real window, because the stand-in
    # tests in test_targeting_window can only see the delegation.
    # The widget shows three decimals, so 0.754884 lands as 0.755 -- that is the widget's rounding and
    # not a second scale.
    assert tw._pxsz_spin.value() == pytest.approx(_OBJECTIVE_10X, abs=5e-4)


# --------------------------------------------------------------------------------------------------
# 1. the disagreement is stated when the IMAGE scale is what changed
# --------------------------------------------------------------------------------------------------

def test_picking_the_objective_AFTER_the_fit_states_the_disagreement_in_the_log(bare):
    """Calibrate first, pick the objective after — the order in which the disagreement is BORN."""
    from raman.app.gui_flows import log_text, text_added
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    # CONTROL: with no image scale yet there is nothing to disagree with, and nothing is said.
    assert _iscale.scale_disagreement(tw._state) is None
    before = log_text(tw)
    assert "the landmark fit measures" not in before
    _pick_10x(tw)
    said = text_added(before, log_text(tw))
    assert "WARNING: the landmark fit measures" in said, (
        f"a 1.3700 um/px fit and a 0.7549 um/px objective now stand in the same session, +81% apart, "
        f"and the log says nothing: {said!r}")
    assert "1.3700" in said and "0.7549" in said, said
    assert "Nothing is blocked" in said


def test_picking_the_objective_AFTER_the_fit_flags_the_fit_READOUT(bare):
    """The readout beside the landmark table is where an operator looks after calibrating; it stayed
    green ('color: #0a8a0a;') with the disagreement standing."""
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    assert "disagrees" not in tw._lbl_fit_accuracy.text(), "control: nothing disagrees yet"
    _pick_10x(tw)
    assert "disagrees" in tw._lbl_fit_accuracy.text(), (
        f"the fit readout is unflagged with a +81% disagreement standing: "
        f"{tw._lbl_fit_accuracy.text()!r} / {tw._lbl_fit_accuracy.styleSheet()!r}")
    assert "#b00" in tw._lbl_fit_accuracy.styleSheet(), tw._lbl_fit_accuracy.styleSheet()


def test_a_disagreement_that_GOES_AWAY_unflags_the_readout_and_is_not_left_stale(bare):
    """The reverse direction, which the old code could not do at all: the readout's red suffix has to
    come OFF when the image scale moves into agreement, or the operator is chasing a warning that has
    already been answered."""
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    _pick_10x(tw)
    assert "disagrees" in tw._lbl_fit_accuracy.text(), "control: the disagreement is flagged"
    tw._state["image_um_per_px"] = _FIT            # the operator corrects the image's own scale
    tw._show_image_scale(_FIT, "corrected by hand")
    assert "disagrees" not in tw._lbl_fit_accuracy.text(), (
        f"the readout still warns after the two scales agree: {tw._lbl_fit_accuracy.text()!r}")
    assert "#0a8a0a" in tw._lbl_fit_accuracy.styleSheet(), tw._lbl_fit_accuracy.styleSheet()


def test_the_readout_is_flagged_exactly_once_however_many_times_the_scale_is_restated(bare):
    """The suffix is appended to a label this method also re-reads, so a second restatement must not
    append a second copy."""
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    _pick_10x(tw)
    tw._restate_scale_in_force()
    tw._restate_scale_in_force()
    assert tw._lbl_fit_accuracy.text().count("disagrees") == 1, tw._lbl_fit_accuracy.text()


# --------------------------------------------------------------------------------------------------
# 2. the always-visible green label says when it has been superseded
# --------------------------------------------------------------------------------------------------

def test_the_green_scale_label_says_the_fit_supersedes_it(bare):
    """The task asked for one short, ALWAYS-VISIBLE statement of the scale in force. The green label
    under the bright field is the one an operator cannot miss, and it named the superseded number."""
    tw = bare.tw
    _pick_10x(tw)
    # CONTROL: with no fit, this label is simply the truth and says nothing extra.
    assert "0.7549" in tw._lbl_bf_scale.text() and "superseded" not in tw._lbl_bf_scale.text(), (
        tw._lbl_bf_scale.text())
    _place_a_fit(tw, _FIT)
    said = tw._lbl_bf_scale.text()
    assert "superseded" in said, (
        f"the most prominent pixel-size statement still names 0.7549 um/px with no qualifier while "
        f"every area uses 1.3700: {said!r}")
    assert "1.3700" in said, said
    assert _iscale.measurement_scale(tw._state)[0] == pytest.approx(_FIT, rel=1e-6), (
        "control: the fit really is the scale in force")


def test_the_green_label_drops_the_supersede_note_when_the_fit_goes(bare):
    tw = bare.tw
    _pick_10x(tw)
    _place_a_fit(tw, _FIT)
    assert "superseded" in tw._lbl_bf_scale.text(), "control"
    tw._state["landmarks"] = []
    tw._state["fit_um_per_px"] = None              # a NEW IMAGE is what really clears the measurement
    tw._refresh_fit_accuracy()
    assert "superseded" not in tw._lbl_bf_scale.text(), tw._lbl_bf_scale.text()
    assert "0.7549" in tw._lbl_bf_scale.text(), tw._lbl_bf_scale.text()


# --------------------------------------------------------------------------------------------------
# 3. a cell size typed in µm is converted at the scale in force
# --------------------------------------------------------------------------------------------------

def test_a_cell_diameter_typed_in_um_is_converted_at_the_scale_in_force(bare):
    """20 µm at the fit's 1.37 µm/px is 15 px. Converted at the placeholder widget it is 26 px, i.e.
    Cellpose is asked for 35.6 µm cells while the panel displays 20 µm and 26 px side by side."""
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    assert tw._pxsz_spin.value() == pytest.approx(_PLACEHOLDER), (
        "control: the hidden widget is still at the shipped placeholder, untouched by the fit")
    tw._seg_mosaic_diam_um.setValue(20.0)          # the operator types a physical cell size
    assert tw._seg_mosaic_diam.value() == 15, (
        f"a 20 um cell was converted at {tw._pxsz_spin.value():.4f} um/px (the hidden widget) instead "
        f"of the {_FIT} um/px in force: got {tw._seg_mosaic_diam.value()} px, expected 15")


def test_the_um_readout_of_a_pixel_diameter_uses_the_scale_in_force_too(bare):
    """The reverse conversion, which is what an operator reads back when writing up a method."""
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    tw._seg_mosaic_diam.setValue(30)
    assert tw._seg_mosaic_diam_um.value() == pytest.approx(30 * _FIT, abs=0.05), (
        f"30 px is reported as {tw._seg_mosaic_diam_um.value()} um, not {30 * _FIT}")


def test_with_no_scale_at_all_the_diameter_conversion_falls_back_to_the_widget(bare):
    """The control that the fallback is kept: a window with no scale from any source still converts
    rather than dividing by zero, exactly as before."""
    tw = bare.tw
    assert _iscale.measurement_scale(tw._state) == (None, None), "control: no scale from any source"
    tw._seg_mosaic_diam_um.setValue(20.0)
    assert tw._seg_mosaic_diam.value() == int(round(20.0 / _PLACEHOLDER))


# --------------------------------------------------------------------------------------------------
# 3b. a RECOVERED fit says how well it fit
# --------------------------------------------------------------------------------------------------

def test_the_restore_states_the_residual_of_a_recovered_fit(bare, tmp_path):
    """A recovered number is adopted over the image's own scale and named "the landmark fit", so the
    restore has to say how well those landmarks fit: "restored the landmark fit's measured pixel size"
    over a fit whose own landmarks miss by 99 um would be this build's own rule broken."""
    from raman.app.gui_flows import log_text, text_added
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    out = tmp_path / "session.zip"
    tw._state["session_path"] = str(out)
    tw._state["_session_bf_path"] = tw._state["bf_path"]  # a real save/open records the image with the file
    tw._save_session()
    before = log_text(tw)
    tw._load_session_path(str(out))
    said = text_added(before, log_text(tw))
    assert "restored the landmark fit's measured pixel size" in said, said
    assert "RMS" in said, (
        f"the restore adopts a fitted pixel size without saying how well its landmarks fit: {said!r}")


# --------------------------------------------------------------------------------------------------
# 4. stored debris verdicts judged at another scale are SAID
# --------------------------------------------------------------------------------------------------

def test_stored_debris_verdicts_judged_at_another_scale_are_stated_at_restore(bare):
    """The well is reopened, its areas are reported at one scale, and the 231 exclusions on Herb's A5
    were judged at another. Nothing in the app compared the two."""
    from raman.app.gui_flows import log_text, text_added
    from raman.imaging import debris_filter as dbf
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    judged_at = _OBJECTIVE_10X                                 # +81% away from the fit in force
    thr = dbf.thresholds_for_scale(judged_at)
    policy = dbf.policy(min_area_px=thr["min_area_px"], large_area_px=thr["large_area_px"],
                        um_per_px=judged_at, um_per_px_source=_iscale.SCALE_SOURCE_OBJECTIVE)
    tw._state["mosaic_cells"] = [
        {"id": 1, "area_px": 1146.0, "excluded": False, "excl_reason": ""},
        {"id": 2, "area_px": 300.0, "excluded": True, "excl_reason": "debris",
         "debris_metrics": {"area_px": 300.0}, "debris_policy": dict(policy)}]
    before = log_text(tw)
    tw._warn_stored_debris_scale()
    said = text_added(before, log_text(tw))
    assert "judged at" in said, (
        f"this well's stored debris verdicts were judged at {judged_at:.4f} um/px while every area is "
        f"now reported at {_FIT} um/px, and nothing says so: {said!r}")
    assert "1.3700" in said and "0.7549" in said, said
    # It has to say what the stored floor COSTS under the scale now in force -- that is the number that
    # made A5 wrong: one 790 px^2 floor, 450 um^2 under one scale and 1821 um^2 under the other.
    assert f"{thr['min_area_px'] * _FIT ** 2:.0f}" in said, said
    assert "Restore Debris Exclusions" in said, said


def test_verdicts_judged_at_the_SCALE_IN_FORCE_say_nothing(bare):
    """The control for the test above, and the case that must stay quiet: most wells were judged at the
    scale they are still reported at, and a warning there would be noise on every reopen."""
    from raman.app.gui_flows import log_text, text_added
    from raman.imaging import debris_filter as dbf
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    thr = dbf.thresholds_for_scale(_FIT)
    tw._state["mosaic_cells"] = [
        {"id": 2, "area_px": 100.0, "excluded": True, "excl_reason": "debris",
         "debris_metrics": {"area_px": 100.0},
         "debris_policy": dbf.policy(min_area_px=thr["min_area_px"],
                                     large_area_px=thr["large_area_px"], um_per_px=_FIT,
                                     um_per_px_source=_iscale.SCALE_SOURCE_FIT)}]
    before = log_text(tw)
    tw._warn_stored_debris_scale()
    assert "judged at" not in text_added(before, log_text(tw)), text_added(before, log_text(tw))


def test_a_well_with_no_stored_verdicts_says_nothing(bare):
    from raman.app.gui_flows import log_text, text_added
    tw = bare.tw
    _place_a_fit(tw, _FIT)
    tw._state["mosaic_cells"] = [{"id": 1, "area_px": 1146.0, "excluded": False, "excl_reason": ""}]
    before = log_text(tw)
    tw._warn_stored_debris_scale()
    assert "judged at" not in text_added(before, log_text(tw)), text_added(before, log_text(tw))
