"""The targeting accuracy limit is the operator's to set, is drawn and named, and Compute Bands says what it holds back.

HERB, well A3 (2026-10-21): "Bug where error circle (smaller red outline) does not go away when deselected or
updated. Cells within the circle are turned green after inputting the Raman results." The circle he saw was not
the error circle: it was the accuracy-limit outline, a second red circle no control hid, which Compute Bands had
used to leave 64 of A3's 131 cells out of the focal bands without a word (its band manifest said 0 dropped).
The error circle itself was 0.9 px across, and stayed on screen over a new bright field.

His decisions: a limit he can set (default 5 um, from the validated rule in core.landmarks), the outline restyled
and named with its own Show/Hide (on by default), the error circle kept in another colour, and Compute Bands to
state the cells beyond the limit and ask "Include them anyway?", recording the answer.

The window here is the real TargetingWindow, built offscreen over a real bright field, with four landmarks
clustered at the image centre so the limit falls inside the image; the expected splits are read from the model
(core.landmarks.AccuracyRegion, tested on its own in test_landmarks) and each test checks first that its split is
not trivial.
"""
import numpy as np
import pytest
import tifffile

from raman.core import landmarks as _lmk
from raman.targeting.test_opening_a_slide_cut_well import _app, _real_window, _ws_pixels  # noqa: F401

UPP = 0.6                                   # um per bright-field pixel the landmarks measure
CENTRE = (650.0, 350.0)
#: Four landmarks in a 40 px square at the centre, one with a 0.4 um stage residual so the error circle has a size.
_LM_PX = [(630.0, 330.0), (670.0, 330.0), (630.0, 370.0), (670.0, 370.0)]
#: Cells at 0, 40, 80, 250 and 450 px from the landmarks' centre, along x.
_CELL_DX = [0.0, 40.0, 80.0, 250.0, 450.0]


def _landmarks(*, stage_ok=True):
    lms = []
    for i, (x, y) in enumerate(_LM_PX):
        sx = 4100.0 + UPP * x + (0.4 if i == 0 else 0.0)
        lms.append({"label": f"L{i + 1}", "pixel": [x, y],
                    "stage": [sx, -2700.0 + UPP * y] if (stage_ok or i < 2) else None, "z": 0.0})
    return lms


def _cells():
    return [{"id": i + 1, "x": CENTRE[0] + dx, "y": CENTRE[1], "area": 80.0, "excluded": False}
            for i, dx in enumerate(_CELL_DX)]


@pytest.fixture
def win(_app, tmp_path, monkeypatch):  # noqa: F811
    from raman.app import dialogs
    from raman.core import qt_worker
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    tw = _real_window()
    path = tmp_path / "BF.tif"
    tifffile.imwrite(str(path), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    tw._state["mosaic_cells"] = _cells()
    tw._state["landmarks"] = _landmarks()
    tw._update_corner_ui()                  # what the landmark table does when a stage XY is typed
    assert tw._state.get("um_per_px") == pytest.approx(UPP, rel=1e-2), "control: the fit did not take"
    return tw


def _inside_ids(tw):
    reg = tw._accuracy_region()
    out = {c["id"] for c in reg.beyond_limit(tw._state["mosaic_cells"])}
    return sorted(c["id"] for c in tw._state["mosaic_cells"] if c["id"] not in out), sorted(out)


def _outline_radius(tw):
    xs, ys = tw._polygon_item.getData()
    if xs is None or len(xs) == 0:
        return 0.0
    return float(np.hypot(np.asarray(xs) - np.mean(xs), np.asarray(ys) - np.mean(ys)).mean())


# --- the limit box ------------------------------------------------------------------------------------------------

def test_the_limit_box_starts_at_five_and_is_the_limit_every_export_uses(win):
    assert win._accuracy_limit_spin.value() == pytest.approx(_lmk.TARGET_ACCURACY_LIMIT_UM) == 5.0
    assert win._accuracy_region().limit_um == 5.0
    win._accuracy_limit_spin.setValue(3.0)
    assert win._accuracy_region().limit_um == 3.0


def test_the_limit_is_saved_with_the_acquisition_settings_and_restored_even_when_absent(win):
    from raman.targeting.targeting_session import acquisition_settings
    win._accuracy_limit_spin.setValue(2.5)
    assert acquisition_settings(win)["accuracy_limit_um"] == 2.5
    win._restore_params(None, {"accuracy_limit_um": 7.5}, set(), "W.zip")
    assert win._accuracy_limit_spin.value() == 7.5
    win._restore_params(None, {}, set(), None)            # a session saved before the box: the default
    assert win._accuracy_limit_spin.value() == 5.0, "the previously open well's limit was kept"
    win._accuracy_limit_spin.setValue(2.5)
    win._restore_params(None, {"accuracy_limit_um": "junk"}, set(), "W.zip")
    assert win._accuracy_limit_spin.value() == 5.0


# --- the outline --------------------------------------------------------------------------------------------------

def test_the_outline_is_drawn_at_the_limit_and_follows_the_box(win):
    r5 = win._accuracy_region().radius_px()
    assert 40 < r5 < 250, f"control: the 5 um disc should fall among the cells ({r5:.1f} px)"
    assert _outline_radius(win) == pytest.approx(r5, rel=1e-3)
    win._accuracy_limit_spin.setValue(10.0)
    r10 = win._accuracy_region().radius_px()
    assert r10 > r5 and _outline_radius(win) == pytest.approx(r10, rel=1e-3)


def test_the_outline_follows_a_refit_from_the_stage_fields_and_goes_when_the_fit_does(win):
    """The stage-coordinate fields refit through _refresh_fit_accuracy alone; the outline used to stay as it was."""
    before = _outline_radius(win)
    assert before > 0
    win._state["landmarks"][3]["stage"][0] += 40.0         # a mistyped coordinate: the fit gets far worse
    win._refresh_fit_accuracy()
    assert _outline_radius(win) == pytest.approx(win._accuracy_region().radius_px(), abs=1e-6)
    assert _outline_radius(win) < before
    win._state["landmarks"] = _landmarks(stage_ok=False)   # two complete landmarks: no fit at all
    win._refresh_fit_accuracy()
    assert win._accuracy_region() is None and _outline_radius(win) == 0.0


def test_show_accuracy_limit_is_on_by_default_and_hides_the_outline_through_refits(win):
    btn = win._btn_accuracy_limit
    assert btn.isChecked() and win._polygon_item.isVisible()
    btn.setChecked(False)
    assert not win._polygon_item.isVisible()
    win._accuracy_limit_spin.setValue(8.0)
    win._refresh_fit_accuracy()
    assert not win._polygon_item.isVisible(), "a refit brought the hidden outline back"
    btn.setChecked(True)
    assert win._polygon_item.isVisible()
    assert _outline_radius(win) == pytest.approx(win._accuracy_region().radius_px(), rel=1e-3)


def test_the_outline_and_the_error_circle_are_told_apart_from_the_red_overlays(win):
    from qtpy.QtCore import Qt

    def _is_red(pen):
        c = pen.color()
        return c.red() > 180 and c.green() < 110 and c.blue() < 110
    outline = win._polygon_item.opts["pen"]
    assert not _is_red(outline) and outline.style() == Qt.PenStyle.DashLine
    assert not _is_red(win._err_circle.pen)
    assert "accuracy limit" in win._btn_accuracy_limit.toolTip().lower()
    assert "red" not in win._btn_err_circle.toolTip().lower()


# --- the readout --------------------------------------------------------------------------------------------------

def test_the_readout_says_how_many_cells_the_limit_keeps_and_leaves_out(win):
    inside, out = _inside_ids(win)
    assert inside and out, f"control: the limit should split the cells ({inside} / {out})"
    text = win._lbl_accuracy_limit.text()
    assert win._lbl_accuracy_limit.isVisible() or not win._lbl_accuracy_limit.isHidden()
    assert f"{len(inside)} of {len(_CELL_DX)} cells inside" in text and f"{len(out)} left out" in text, text
    assert "5 µm" in text, text


def test_a_limit_below_what_the_fit_can_reach_says_so_and_how_to_lower_it(win):
    best = win._accuracy_region().best_error_um()
    win._accuracy_limit_spin.setValue(max(0.5, np.floor(best) - 0.5))
    text = win._lbl_accuracy_limit.text()
    assert "add landmarks" in text.lower() and f"{best:.1f} µm" in text, text
    assert _outline_radius(win) == 0.0


# --- the error circle ---------------------------------------------------------------------------------------------

def test_the_error_circle_goes_with_the_fit_and_with_a_new_bright_field(win, tmp_path):
    win._btn_err_circle.setChecked(True)
    assert win._err_circle.isVisible(), "control: the error circle shows over a fit"
    win._state["landmarks"] = _landmarks(stage_ok=False)
    win._refresh_fit_accuracy()
    assert not win._err_circle.isVisible() and not win._btn_err_circle.isChecked()
    assert win._btn_err_circle.text() == "Show Error Circle"
    win._state["landmarks"] = _landmarks()
    win._update_corner_ui()
    win._btn_err_circle.setChecked(True)
    assert win._err_circle.isVisible()
    path = tmp_path / "BF2.tif"
    tifffile.imwrite(str(path), _ws_pixels())
    win._apply_bf_loaded(win._read_bf_arrays(str(path)))
    assert not win._err_circle.isVisible() and not win._btn_err_circle.isChecked()


# --- Compute Bands ------------------------------------------------------------------------------------------------

def _press_compute(win, monkeypatch, answer):
    from raman.app import dialogs
    asked = []

    def _question(_parent, text, **kw):
        asked.append((text, kw))
        if answer is None:
            raise AssertionError(f"asked: {text}")
        return answer
    monkeypatch.setattr(dialogs, "question", _question)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    win._on_compute_bands()
    return asked


def _banded(win):
    bp = win._state.get("band_plan") or {}
    return sorted(i for ids in (bp.get("band_cells") or {}).values() for i in ids)


def test_compute_bands_states_the_cells_beyond_the_limit_and_leaves_them_out_on_no(win, monkeypatch):
    inside, out = _inside_ids(win)
    asked = _press_compute(win, monkeypatch, False)
    assert len(asked) == 1, asked
    text, kw = asked[0]
    assert f"{len(out)} candidate cell(s)" in text and "5 µm" in text and "Include them anyway?" in text, text
    assert kw.get("default_no") is True
    assert _banded(win) == inside
    rec = win._state.get("band_accuracy")
    assert rec == {"rule": _lmk.ACCURACY_RULE, "limit_um": 5.0, "include_low": False, "answered": True,
                   "held_back": out}
    assert win._state["band_plan"]["accuracy"] == rec
    assert f"{len(out)} cell(s) beyond the 5 µm accuracy limit" in win._status_box.toPlainText()


def test_compute_bands_bands_them_too_on_yes(win, monkeypatch):
    inside, out = _inside_ids(win)
    _press_compute(win, monkeypatch, True)
    assert _banded(win) == sorted(inside + out)
    assert win._state["band_accuracy"]["include_low"] is True and win._state["band_accuracy"]["held_back"] == out


def test_the_answer_stands_until_the_cells_beyond_the_limit_change(win, monkeypatch):
    _press_compute(win, monkeypatch, True)
    assert not _press_compute(win, monkeypatch, None), "asked again about the same cells"
    win._band_tol_spin.setValue(win._band_tol_spin.value() + 1.0)          # a tolerance change recomputes too
    assert win._state["band_accuracy"]["include_low"] is True
    win._accuracy_limit_spin.setValue(3.0)                               # other cells are beyond 3 um
    asked = _press_compute(win, monkeypatch, False)
    assert len(asked) == 1 and "3 µm" in asked[0][0]
    assert win._state["band_accuracy"]["limit_um"] == 3.0


def test_with_every_cell_inside_nothing_is_asked(win, monkeypatch):
    win._accuracy_limit_spin.setValue(100.0)
    assert not _inside_ids(win)[1], "control: every cell is inside 100 um"
    assert not _press_compute(win, monkeypatch, None)
    assert win._state["band_accuracy"]["held_back"] == [] and _banded(win) == [c["id"] for c in _cells()]


def test_a_new_limit_withdraws_bands_computed_under_another(win, monkeypatch):
    _press_compute(win, monkeypatch, False)
    assert win._state.get("band_plan") is not None
    win._accuracy_limit_spin.setValue(4.0)
    assert win._state.get("band_plan") is None
    assert "press Compute Bands" in win._lbl_fb_status.text()


# --- the record ---------------------------------------------------------------------------------------------------

def test_the_band_export_manifest_records_the_limit_the_choice_and_the_cells_held_back(win, monkeypatch):
    _, out = _inside_ids(win)
    _press_compute(win, monkeypatch, False)
    man = win._accuracy_manifest(band_accuracy=win._state["band_plan"]["accuracy"])
    assert man["limit_um"] == 5.0 and man["rule"] == _lmk.ACCURACY_RULE
    assert man["low_accuracy_cells_included"] is False and man["cells_beyond_limit_at_compute_bands"] == len(out)
    whole = win._accuracy_manifest()
    assert whole["rule"] == _lmk.ACCURACY_RULE and "cells_beyond_limit_at_compute_bands" not in whole


def test_a_reopened_well_is_banded_under_its_saved_choice_without_asking(win, monkeypatch):
    inside, out = _inside_ids(win)
    _press_compute(win, monkeypatch, True)
    disp = {"focal_bands_computed": True, "band_accuracy": dict(win._state["band_accuracy"]),
            "bands_exported": [0], "bands_collected": [0], "band_npts": {"0": 1}}
    win._accuracy_limit_spin.setValue(2.5)                  # the box now says something else
    win._state.update(band_plan=None, band_accuracy=None)
    from raman.app import dialogs
    monkeypatch.setattr(dialogs, "question", lambda *a, **k: pytest.fail("asked on reopen"))
    win._restore_display({}, {"display": disp}, set(), "W.zip")
    assert _banded(win) == sorted(inside + out)
    assert win._state["band_accuracy"]["include_low"] is True and win._state["band_accuracy"]["limit_um"] == 5.0


def test_a_round_exported_before_the_new_rule_keeps_its_cells_on_reopen(win, monkeypatch):
    """No record: its bands were computed under the rule of 2026-10-02 at 10 um, and one was exported."""
    from raman.app import dialogs
    monkeypatch.setattr(dialogs, "question", lambda *a, **k: pytest.fail("asked on reopen"))
    win._accuracy_limit_spin.setValue(3.0)                   # the box says 3 um: not what the round was banded at
    pix = [lm["pixel"] for lm in win._state["landmarks"]]
    rms = win._accuracy_region().sigma_um                    # any scatter: the legacy floor (2 um) governs here
    old = _lmk.AccuracyRegion(pix, 0.0, limit_um=_lmk.LEGACY_ACCURACY_LIMIT_UM, rule=_lmk.LEGACY_ACCURACY_RULE)
    assert rms <= 2.0
    old_out = {c["id"] for c in old.beyond_limit(win._state["mosaic_cells"])}
    now_in, _now_out = _inside_ids(win)
    want = sorted(c["id"] for c in _cells() if c["id"] not in old_out)
    assert want != now_in, "control: the two rules must band different cells here"
    disp = {"focal_bands_computed": True, "bands_exported": [0], "bands_collected": [0], "band_npts": {"0": 1}}
    win._restore_display({}, {"display": disp}, set(), "W.zip")
    assert _banded(win) == want
    assert win._state["band_plan"]["accuracy"]["rule"] == _lmk.LEGACY_ACCURACY_RULE
    assert "2026-10-02" in win._status_box.toPlainText()


def test_a_reopened_well_with_nothing_exported_and_no_record_uses_the_box(win, monkeypatch):
    from raman.app import dialogs
    monkeypatch.setattr(dialogs, "question", lambda *a, **k: pytest.fail("asked on reopen"))
    inside, out = _inside_ids(win)
    win._restore_display({}, {"display": {"focal_bands_computed": True}}, set(), "W.zip")
    assert _banded(win) == inside
    assert win._state["band_accuracy"]["held_back"] == out and win._state["band_accuracy"]["include_low"] is False
    assert win._state["band_accuracy"]["answered"] is False, "nobody was asked: the record must not say so"


def test_a_new_round_forgets_the_last_rounds_choice(win, monkeypatch):
    _press_compute(win, monkeypatch, True)
    win._reset_band_lifecycle()
    assert win._state.get("band_accuracy") is None


# --- review of 2026-10-21 ---------------------------------------------------------------------------------------

def test_a_reopen_that_asked_nobody_does_not_stand_in_for_an_answer(win, monkeypatch):
    """A well saved before the question, with bands computed and nothing exported, re-bands on reopen under the
    box's limit without asking — and the next Compute Bands must still ask, not reuse that unasked "No"."""
    from raman.app import dialogs
    inside, out = _inside_ids(win)
    monkeypatch.setattr(dialogs, "question", lambda *a, **k: pytest.fail("asked on reopen"))
    win._restore_display({}, {"display": {"focal_bands_computed": True}}, set(), "W.zip")
    asked = _press_compute(win, monkeypatch, True)
    assert len(asked) == 1, "the unasked reopen record was reused as Herb's answer"
    assert _banded(win) == sorted(inside + out) and win._state["band_accuracy"]["answered"] is True
    man = win._accuracy_manifest(band_accuracy=win._state["band_plan"]["accuracy"])
    assert man["cells_beyond_limit_answered"] is True and man["low_accuracy_cells_included"] is True


def test_changing_the_limit_marks_the_well_unsaved(win):
    win._mark_clean()
    assert not win._state.get("_dirty"), "control: clean after a mark"
    win._accuracy_limit_spin.setValue(7.0)
    assert win._state.get("_dirty"), "a new limit is a saved setting, and could be lost without a prompt"


def test_with_every_cell_beyond_the_limit_export_asks_instead_of_refusing(win, monkeypatch, tmp_path):
    from raman.app import dialogs
    win._accuracy_limit_spin.setValue(0.5)                  # below what four landmarks can reach
    assert not _inside_ids(win)[0], "control: no cell is within the limit"
    win._out_csv_edit.setText(str(tmp_path / "w.csv"))
    win._refresh_export_preview()
    assert win._export_btn.isEnabled(), "the export was a dead end: refused, promising a question"
    asked = []
    monkeypatch.setattr(dialogs, "question", lambda _p, text, **k: asked.append(text) or True)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    msg = win._export_with_confirm()
    assert asked and "Include them anyway?" in asked[0], (msg, asked)
    assert not str(msg).startswith(("ERROR", "Cancelled")), msg
    asked.clear()
    monkeypatch.setattr(dialogs, "question", lambda _p, text, **k: asked.append(text) or False)
    msg = win._export_with_confirm()
    assert asked and str(msg).startswith("Cancelled") and "beyond the targeting accuracy limit" in msg, msg


def test_a_band_plan_withdrawn_by_a_new_limit_is_still_checked_after_a_reopen(win, monkeypatch):
    """Mid-round: bands exported, then the limit changed (the plan is withdrawn, the tracking kept), saved and
    reopened. The next Compute Bands must compare the new layout with the withdrawn plan's and audit and clear
    the tracking if it moved — the reopen used to lose the old layout and keep the marks unchecked."""
    from raman.targeting.targeting_session import withdrawn_band_plan_sig
    _press_compute(win, monkeypatch, False)
    sig = win._state.get("_band_plan_sig")
    win._state.update(bands_exported={0}, bands_collected={0}, band_npts={0: 1})
    win._accuracy_limit_spin.setValue(9.0)                   # the plan is withdrawn
    assert win._state.get("band_plan") is None
    saved = withdrawn_band_plan_sig(win._state)
    assert saved == list(sig), "the withdrawn plan's layout is not saved"
    disp = {"focal_bands_computed": False, "bands_exported": [0], "bands_collected": [0], "band_npts": {"0": 1},
            "withdrawn_band_plan_sig": saved}
    win._restore_display({}, {"display": disp}, set(), "W.zip")
    assert win._state.get("_band_plan_sig") == tuple(sig)
    assert withdrawn_band_plan_sig({"band_plan": {"plan": 1}, "_band_plan_sig": sig, "bands_exported": {0}}) is None


def test_the_readout_follows_the_cells_and_says_what_to_do_about_those_left_out(win):
    text = win._lbl_accuracy_limit.text()
    assert "left out" in text and "add landmarks" in text.lower(), text
    for c in win._state["mosaic_cells"]:
        c["excluded"] = c["id"] == 1
    win._show_mosaic_cells()                                 # what every exclusion and segmentation ends with
    inside, out = _inside_ids(win)
    assert f"{len(inside) - 1} of {len(_CELL_DX) - 1} cells inside" in win._lbl_accuracy_limit.text()


def test_the_sensor_grid_says_and_records_its_limit(win):
    import inspect
    from raman.targeting import targeting_sensor_placement as tsp
    src = inspect.getsource(tsp)
    assert "targeting_accuracy" in src, "the sensor grid's manifest does not record the limit it was clipped at"
    assert "{self._accuracy_limit_um():g} µm" in src


def test_the_compute_bands_question_says_the_cells_are_candidates(win, monkeypatch):
    asked = _press_compute(win, monkeypatch, False)
    assert "candidate" in asked[0][0] and "gate" in asked[0][0], asked[0][0]
