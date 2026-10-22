"""When the well cannot be found, a red circle is put on the image for the operator to place.

HERB, 2026-10-20, at the microscope: "the well finder failed in this case and the user is told to draw/place the
well outline circle but they have no tools to do this. This also prevents cell segmentation from moving forward.
When finding a well fails we need the ability to spawn a red circle outline on the image that the user can
resize (stays a circle though) and move around the image themselves."

Before this, the refusal said "Draw one circle on the well and press Find Wells again", but the one-well Well
panel had no way to put a circle on the image: only Find Well Outline placed one, "Unlock Well Outline" only
frees a circle that exists, and "Add One More Well" (slide panel only) adds a rectangle.

HIS DECISIONS, 2026-10-20:
* the circle appears by itself when finding fails, AND a "Place Circle by Hand" button puts one there any time;
* it starts on the finder's best guess when there is one (the floor it nearly accepted), else centred at 80% of
  the image's shorter side;
* Segment Cells uses it as placed.

REVIEW, 2026-10-20 (a fresh reviewer per lens, each finding re-checked by a second): a failed re-press must leave an
outline already on the image as it is; no one-well message may say "draw one circle" in any case, or "slide", or
"Find Wells"; Segment Cells must not blame a red circle that is not there; the wording names the handle that
resizes; and the launch test must prove the circle as dragged is what segmentation gets.

Driven on the real ``TargetingWindow`` built offscreen and the real experiment controller.
"""
import numpy as np
import pytest
import tifffile

from raman.imaging import well_detection as wd
from raman.session import image_layout as _il
from raman.targeting import targeting_slide_regions as tsr
from raman.targeting.test_one_well_is_named_after_its_filed_well import (  # noqa: F401 - fixtures
    _app, _open_a_well, _record, _regions, _said, _well_image, rig,
)

#: The finder's two refusals on Herb's real image of 2026-10-20, as the detector wrote them.
_HERBS_NOTES = [
    "The wells on this image do not agree on a size — only 31% of the circles found fit a radius of 664 px, "
    "and 60% is needed. Draw one circle on one well and press Find Wells again; the rest are the same size.",
    "The dark floor on this image is not a clean circle (78% overlap with a circle, 95% needed), so the well "
    "was not placed automatically. Draw one circle on the well and press Find Wells again.",
]
#: The slide detector's refusal at a pinned radius, lower-case "draw" inside the sentence.
_PINNED_REFUSAL = ("No wells were found on this slide at a radius of 150 px. Place them by hand, or draw one circle "
                   "on a well and press Find Wells again.")
#: What no one-well message may say: a tool that panel does not have, or a slide's words.
_NOT_ON_A_ONE_WELL_PANEL = ("draw one circle", "place them by hand", "find wells", "slide", "place boxes",
                            "add one more well", "drag its edge")


def _refused_well_image(path):
    """A dark well floor, off the image's centre, with a dark bar through it: the finder sees a floor that is
    not a clean disc (82% overlap, 95% needed) and refuses. Its best guess, about (240, 170) radius 116, is far
    from the centred fallback (200, 200) radius 160, so a test can tell which one the circle started on."""
    h, w = 400, 400
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.full((h, w), 30000, np.uint16)
    img[(yy - 170) ** 2 + (xx - 250) ** 2 < 110 ** 2] = 2000
    img[160:180, :] = 2000
    tifffile.imwrite(str(path), img)
    return str(path)


def _clean_well_image(path):
    """A clean dark well floor the floor finder accepts (a disc, 100% overlap): the well IS found."""
    yy, xx = np.mgrid[0:400, 0:400]
    img = np.where((yy - 200) ** 2 + (xx - 200) ** 2 < 150 ** 2, 2000, 30000).astype(np.uint16)
    tifffile.imwrite(str(path), img)
    return str(path)


def _clean_in_well(rig, well="B3"):
    _open_a_well(rig, well)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_clean_well_image(rig.tmp / "clean.tif")))
    _il.record_answer(rig.st, _il.ONE_WELL)


def _finders_guess(rig):
    best = []
    ov = wd.overview_from_array(rig.st["bf_img"])
    assert wd.find_single_well(ov.image, stride=ov.stride, notes=[], best=best) is None and len(best) == 1
    return best[0]


def _rgb(roi):
    return tuple(roi.pen.color().getRgb()[:3])


def _one_row(rig):
    rows = getattr(rig.tw, "_slide_region_rows", [])
    assert len(rows) == 1, f"expected one outline, got {len(rows)}"
    return rows[0]


def _circle_of(roi):
    w = float(roi.size()[0])
    return float(roi.pos()[0]) + w / 2.0, float(roi.pos()[1]) + w / 2.0, w / 2.0


def _boxes(monkeypatch):
    from raman.app import dialogs
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _o, msg, **_k: said.append(str(msg)))
    return said


def _says_nothing_a_one_well_panel_cannot_do(text):
    low = text.lower()
    bad = [w for w in _NOT_ON_A_ONE_WELL_PANEL if w in low]
    assert not bad, f"{bad} in: {text}"


def _refused_in_well(rig, well="B3"):
    """Well ``well`` of an experiment is open, and the image on screen is one the finder refuses."""
    _open_a_well(rig, well)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_refused_well_image(rig.tmp / "refused.tif")))
    _il.record_answer(rig.st, _il.ONE_WELL)


def _finders_fail(monkeypatch, *, slide_note=_PINNED_REFUSAL, raises=None):
    """Both finders fail whatever the image: the slide detector refuses (or raises), the floor is not a disc."""
    def _find_wells(*_a, notes=None, **_k):
        if raises is not None:
            raise raises
        if notes is not None:
            notes.append(slide_note)
        return []

    def _single(*_a, notes=None, best=None, **_k):
        if notes is not None:
            notes.append(_HERBS_NOTES[1])
        return None
    monkeypatch.setattr(wd, "find_wells", _find_wells)
    monkeypatch.setattr(wd, "find_single_well", _single)


# --- the record and the words, without a window -----------------------------------------------------------

def test_the_hand_circle_starts_on_the_finders_guess():
    c = tsr.hand_circle((400.0, 400.0), {"cx": 210.0, "cy": 190.0, "r": 140.0})
    assert (c["cx"], c["cy"], c["r"]) == (210.0, 190.0, 140.0)
    assert c["kind"] == "circle" and c["detector"] == tsr.HAND_CIRCLE_DETECTOR
    assert c["operator_edited"] is True, "a hand circle is not a fit, so it must not claim one"
    assert c["fit"]["rms_px"] is None and c["fit"]["inlier_frac"] is None
    assert (c["row"], c["col"]) == (0, 0)
    assert tsr.fit_verdict(c["fit"], c["operator_edited"])[0] == "placed by hand"


def test_with_no_guess_the_hand_circle_is_centred_at_80_percent_of_the_shorter_side():
    c = tsr.hand_circle((600.0, 400.0), None)
    assert (c["cx"], c["cy"], c["r"]) == (300.0, 200.0, 160.0)


@pytest.mark.parametrize("guess", [{"cx": -50.0, "cy": 200.0, "r": 100.0}, {"cx": 200.0, "cy": 200.0, "r": 0.0},
                                   {"cx": 200.0, "cy": 900.0, "r": 100.0}, {"cx": 200.0, "cy": 200.0}])
def test_an_unusable_guess_falls_back_to_the_centre(guess):
    c = tsr.hand_circle((400.0, 400.0), guess)
    assert (c["cx"], c["cy"], c["r"]) == (200.0, 200.0, 160.0)


def test_the_one_well_words_keep_the_finders_facts_and_drop_every_instruction():
    facts = tsr.one_well_facts(_HERBS_NOTES + [_PINNED_REFUSAL])
    assert facts == [
        "The wells on this image do not agree on a size — only 31% of the circles found fit a radius of 664 px, "
        "and 60% is needed.",
        "The dark floor on this image is not a clean circle (78% overlap with a circle, 95% needed), so the "
        "well was not placed automatically.",
        "No wells were found on this slide at a radius of 150 px.",
    ], facts
    low = " ".join(facts).lower()
    assert "draw one circle" not in low and "place them by hand" not in low and "again" not in low


def test_the_instruction_names_the_handle_that_resizes():
    for said in (tsr.HAND_CIRCLE_SAID, tsr.HAND_CIRCLE_UNNAMED_SAID, tsr.KEPT_OUTLINE_SAID):
        _says_nothing_a_one_well_panel_cannot_do(said)
    assert "small square on its rim" in tsr.HAND_CIRCLE_SAID and "red circle" in tsr.HAND_CIRCLE_SAID
    from raman.targeting import targeting_segmentation as tseg
    assert "small square on its rim" in tseg.HAND_CIRCLE_SEGMENT_SAID


# --- the finder hands back the circle it nearly accepted --------------------------------------------------

def test_a_refused_floor_hands_back_its_circle_as_the_best_guess(tmp_path):
    img = tifffile.imread(_refused_well_image(tmp_path / "r.tif"))
    ov = wd.overview_from_array(img)
    best = []
    assert wd.find_single_well(ov.image, stride=ov.stride, notes=[], best=best) is None
    assert len(best) == 1, best
    g = best[0]
    assert abs(g["cx"] - 240.0) < 8 and abs(g["cy"] - 170.0) < 8 and 105.0 < g["r"] < 125.0, g
    assert 0.0 < g["overlap"] < wd.SINGLE_WELL_MIN_IOU, g


def test_a_uniform_image_and_an_accepted_floor_give_no_best_guess():
    uniform = np.full((200, 200), 1000.0, np.float32)
    best = []
    assert wd.find_single_well(uniform, stride=1, notes=[], best=best) is None and best == []
    yy, xx = np.mgrid[0:400, 0:400]
    disc = np.where((yy - 200) ** 2 + (xx - 200) ** 2 < 150 ** 2, 2000.0, 30000.0).astype(np.float32)
    assert wd.find_single_well(disc, stride=1, notes=[], best=best) is not None and best == []


# --- the panel ----------------------------------------------------------------------------------------------

def test_a_failed_find_puts_a_red_unlocked_circle_on_the_finders_guess(rig, monkeypatch):
    said = _boxes(monkeypatch)
    _refused_in_well(rig)
    guess = _finders_guess(rig)
    rig.tw._on_find_wells()
    roi, combo, row = _one_row(rig)
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR, _rgb(roi)
    assert roi.translatable is True and all(h.isVisible() for h in roi.getHandles()), "it must move at once"
    assert rig.tw._chk_unlock_wells.isChecked()
    cx, cy, r = _circle_of(roi)
    assert (cx, cy, r) == pytest.approx((guess["cx"], guess["cy"], guess["r"]), abs=1.0), "not on the guess"
    assert _regions(rig) == ["B3"] and combo.currentData() == "B3", "named after the well it is filed under"
    assert rig.st["slide_region_wells"]["B3"]["detector"] == tsr.HAND_CIRCLE_DETECTOR
    assert "placed by hand" in row._region_label.text()
    assert len(said) == 1, said
    assert "not a clean circle" in said[0] and tsr.HAND_CIRCLE_SAID in said[0], said[0]
    _says_nothing_a_one_well_panel_cannot_do(said[0])


def test_the_red_circle_moves_and_stays_a_circle_when_resized(rig, monkeypatch):
    from qtpy.QtCore import QPointF
    _boxes(monkeypatch)
    _refused_in_well(rig)
    rig.tw._on_find_wells()
    roi = _one_row(rig)[0]
    before = float(roi.size()[0])
    handle = roi.getHandles()[0]
    at = roi.mapToParent(handle.pos())
    roi.movePoint(handle, QPointF(at.x() + 40.0, at.y() + 5.0), finish=True)
    w, h = (float(v) for v in roi.size())
    assert abs(w - h) < 1e-6 and w > before, (w, h, before)
    roi.translate([15.0, -10.0], finish=True)
    rec = rig.st["slide_region_wells"]["B3"]
    assert rec["r"] == pytest.approx(w / 2.0) and rec["operator_edited"] is True
    assert rec["cx"] == pytest.approx(float(roi.pos()[0]) + w / 2.0), "the stored circle follows the drag"
    assert rec["detector"] == tsr.HAND_CIRCLE_DETECTOR


def test_a_failed_refind_leaves_the_found_circle_as_it_is(rig, monkeypatch):
    """Review 2026-10-20: a second press that finds nothing turned a found, locked circle into a red 'placed by
    hand' one, and on an image with several outlines wiped them all."""
    said = _boxes(monkeypatch)
    _clean_in_well(rig)
    rig.tw._on_find_wells()                       # the floor finder places it
    roi = _one_row(rig)[0]
    found = dict(rig.st["slide_region_wells"]["B3"])
    assert found["detector"] == wd.SINGLE_WELL_DETECTOR and roi.translatable is False, "control"
    _finders_fail(monkeypatch)
    rig.tw._on_find_wells()
    roi = _one_row(rig)[0]
    assert rig.st["slide_region_wells"]["B3"] == found, "the found circle's record changed"
    assert _rgb(roi) != tsr.HAND_CIRCLE_COLOUR and roi.translatable is False
    assert not rig.tw._chk_unlock_wells.isChecked()
    assert len(said) == 1 and tsr.KEPT_OUTLINE_SAID in said[0], said
    _says_nothing_a_one_well_panel_cannot_do(said[0])


def test_several_outlines_are_kept_when_a_find_on_an_unmarked_image_fails(rig, monkeypatch):
    _boxes(monkeypatch)
    _il.record_answer(rig.st, None)               # a session saved before the image-layout question
    rig.tw._apply_found_wells([_record(0, 0, 100.0, 100.0, 60.0), _record(0, 1, 300.0, 100.0, 60.0),
                               _record(0, 2, 200.0, 300.0, 60.0)])
    before = sorted(rig.st.get("slide_regions") or {})
    assert len(before) == 3, before
    _finders_fail(monkeypatch)
    rig.tw._apply_found_wells([], notes=[_PINNED_REFUSAL])
    assert sorted(rig.st.get("slide_regions") or {}) == before and len(rig.tw._slide_region_rows) == 3


def test_after_a_hand_circle_find_well_outline_still_tries_the_floor(rig, monkeypatch):
    """Review 2026-10-20: with one outline on the image the search is pinned to its radius, and the floor finder
    was skipped, so a well it accepts at 100% was never found once a red circle was there."""
    _boxes(monkeypatch)
    _clean_in_well(rig)
    rig.tw._on_place_circle_by_hand()
    assert _rgb(_one_row(rig)[0]) == tsr.HAND_CIRCLE_COLOUR, "control"
    monkeypatch.setattr(wd, "find_wells", lambda *_a, notes=None, **_k: (notes.append(_PINNED_REFUSAL)
                                                                         if notes is not None else None) or [])
    rig.tw._on_find_wells()
    roi = _one_row(rig)[0]
    assert rig.st["slide_region_wells"]["B3"]["detector"] == wd.SINGLE_WELL_DETECTOR
    assert _rgb(roi) != tsr.HAND_CIRCLE_COLOUR and roi.translatable is False


def test_a_find_that_raises_on_a_one_well_image_still_tries_the_floor(rig, monkeypatch):
    """The slide detector raises on some single wells ("detected a 7x6 grid of wells, but well ids only reach
    4x6"); the floor finder must still run, and its guess start the red circle."""
    said = _boxes(monkeypatch)
    _refused_in_well(rig)
    guess = _finders_guess(rig)

    def _raise(*_a, **_k):
        raise ValueError("detected a 7x6 grid of wells, but well ids only reach 4x6 (A1..D6)")
    monkeypatch.setattr(wd, "find_wells", _raise)
    rig.tw._on_find_wells()
    roi = _one_row(rig)[0]
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR
    assert _circle_of(roi) == pytest.approx((guess["cx"], guess["cy"], guess["r"]), abs=1.0)
    assert len(said) == 1 and tsr.HAND_CIRCLE_SAID in said[0], said
    _says_nothing_a_one_well_panel_cannot_do(said[0])
    assert "7x6" not in said[0], "the slide detector's grid is nothing to a one-well image"


def test_any_other_find_error_on_a_one_well_image_leaves_a_red_circle(rig, monkeypatch):
    said = _boxes(monkeypatch)
    _refused_in_well(rig)
    _finders_fail(monkeypatch, raises=RuntimeError("the overview could not be read"))
    rig.tw._on_find_wells()
    roi = _one_row(rig)[0]
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR and _circle_of(roi) == pytest.approx((200.0, 200.0, 160.0))
    assert len(said) == 1 and "the overview could not be read" in said[0] and tsr.HAND_CIRCLE_SAID in said[0]
    _says_nothing_a_one_well_panel_cannot_do(said[0])


def test_a_red_circle_left_without_a_well_says_to_choose_one(rig, monkeypatch):
    """No experiment open and the which-well question declined: 'then press Segment Cells' would only refuse."""
    said = _boxes(monkeypatch)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_refused_well_image(rig.tmp / "refused.tif")))
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.layout = (_il.UNANSWERED, None)
    rig.tw._on_find_wells()
    assert _rgb(_one_row(rig)[0]) == tsr.HAND_CIRCLE_COLOUR and _regions(rig) == []
    assert len(said) == 1 and tsr.HAND_CIRCLE_UNNAMED_SAID in said[0], said


def test_the_button_puts_a_red_circle_any_time_and_starts_on_the_outline_already_there(rig, monkeypatch):
    _boxes(monkeypatch)
    _open_a_well(rig, "B3")
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.tw._sync_slide_wells_mode()
    btn = rig.tw._place_by_hand_btn
    assert btn.text() == "Place Circle by Hand" and not btn.isHidden()
    btn.click()                                    # nothing on the image yet: centred, 80% of the shorter side
    roi = _one_row(rig)[0]
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR and float(roi.size()[0]) == pytest.approx(320.0)
    rig.tw._apply_found_wells([_record(cx=210.0, cy=190.0, r=150.0)])
    found = _one_row(rig)[0]
    assert _rgb(found) != tsr.HAND_CIRCLE_COLOUR, "a found circle keeps the normal colour"
    assert found.translatable is False, "a found circle still comes in locked"
    btn.click()                                    # an outline is there: the red one starts on it
    roi = _one_row(rig)[0]
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR and roi.translatable is True
    assert float(roi.size()[0]) == pytest.approx(300.0)
    assert float(roi.pos()[0]) == pytest.approx(60.0) and float(roi.pos()[1]) == pytest.approx(40.0)
    assert _regions(rig) == ["B3"]


def test_the_button_waits_for_a_find_that_is_still_running(rig, monkeypatch):
    """Review 2026-10-20: pressed during a Find, the circle was placed, Find re-enabled, and the run's late result
    then replaced the operator's circle."""
    said = _boxes(monkeypatch)
    _open_a_well(rig, "B3")
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.tw._slide_wells_find_btn.setEnabled(False)          # what _on_find_wells does while its run is out
    assert rig.tw._on_place_circle_by_hand() is False
    assert getattr(rig.tw, "_slide_region_rows", []) == [] and not rig.tw._slide_wells_find_btn.isEnabled()
    assert len(said) == 1 and "still running" in said[0], said


def test_the_button_is_only_on_the_one_well_panel(rig):
    _il.record_answer(rig.st, _il.SLIDE)
    rig.tw._sync_slide_wells_mode()
    assert rig.tw._place_by_hand_btn.isHidden()
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.tw._sync_slide_wells_mode()
    assert not rig.tw._place_by_hand_btn.isHidden()


def test_with_no_image_the_button_says_to_load_one(rig, monkeypatch):
    said = _boxes(monkeypatch)
    rig.st["bf_img"] = None
    rig.tw._on_place_circle_by_hand()
    assert getattr(rig.tw, "_slide_region_rows", []) == [] and len(said) == 1 and "bright field" in said[0]


def test_a_slide_that_finds_nothing_is_told_as_before_and_given_no_circle(rig, monkeypatch):
    said = _boxes(monkeypatch)
    _il.record_answer(rig.st, _il.SLIDE)
    rig.tw._apply_found_wells([], notes=["Nothing here."])
    assert getattr(rig.tw, "_slide_region_rows", []) == [] and said == ["Nothing here."]


def test_a_hand_circle_comes_back_red_after_a_restore(rig, monkeypatch):
    _boxes(monkeypatch)
    _refused_in_well(rig)
    rig.tw._on_find_wells()
    rig.tw._restore_region_boxes()
    roi = _one_row(rig)[0]
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR and _regions(rig) == ["B3"]


# --- Segment Cells ------------------------------------------------------------------------------------------

def _press_segment_cells_nucleus_seeded(rig, monkeypatch):
    """Press Segment Cells with the nucleus-seeded model. The reason under the button when this press did not
    start a run, or "" when it did (the label is hidden on a launch and keeps its old text)."""
    from raman.targeting import targeting_segmentation as tseg
    monkeypatch.setattr(tseg, "_fls_loaded", lambda _st: True)
    combo = rig.tw._seg_model_combo
    combo.setCurrentIndex(combo.findData("nucleus_seeded"))
    seg_on = rig.tw._seg_input_combo          # the bright field, so no stain plane is read before the gate
    seg_on.setCurrentIndex(seg_on.findData("bf"))
    launches = getattr(rig.tw, "_seg_launches", 0)
    rig.tw._on_segment_cells_pressed()
    lbl = rig.tw._lbl_seg_reason
    return "" if getattr(rig.tw, "_seg_launches", 0) != launches or lbl.isHidden() else lbl.text()


def test_segment_cells_with_no_well_puts_the_red_circle_and_stops_with_its_instruction(rig, monkeypatch):
    _boxes(monkeypatch)
    _refused_in_well(rig)
    guess = _finders_guess(rig)
    reason = _press_segment_cells_nucleus_seeded(rig, monkeypatch)
    roi = _one_row(rig)[0]
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR and roi.translatable is True
    assert _circle_of(roi) == pytest.approx((guess["cx"], guess["cy"], guess["r"]), abs=1.0)
    assert "red circle" in reason and "Segment Cells again" in reason, reason
    _says_nothing_a_one_well_panel_cannot_do(reason)
    assert getattr(rig.tw, "_seg_launches", 0) == 0, "nothing may be segmented before the circle is placed"


def test_segment_cells_then_segments_inside_the_red_circle_as_dragged(rig, monkeypatch):
    """Herb's decision: Segment Cells uses the circle as placed. The engine is stubbed to record what it was
    given; the stain plane is stubbed so the run gets past the gate to it."""
    import raman.imaging.nucleus_seeded as ns
    _boxes(monkeypatch)
    _refused_in_well(rig)
    _press_segment_cells_nucleus_seeded(rig, monkeypatch)
    roi = _one_row(rig)[0]
    roi.translate([25.0, -10.0], finish=True)
    dragged = dict(rig.st["slide_region_wells"]["B3"])
    plane = np.full((400, 400), 1000.0, np.float32)
    monkeypatch.setattr(type(rig.tw), "_segmentation_fl_choice", lambda _self: (plane, (0, 0)), raising=False)
    monkeypatch.setattr(type(rig.tw), "_segmentation_fl_source",
                        lambda _self: {"fl_cid": "blue", "fl_name": "DAPI", "fl_offset": [0, 0], "fl_rot": 0},
                        raising=False)
    got = {}

    def _engine(*a, **k):
        got.update(k)
        raise RuntimeError("stop here: the test only needs what the engine was given")
    monkeypatch.setattr(ns, "segment_nucleus_seeded_regions", _engine)
    assert _press_segment_cells_nucleus_seeded(rig, monkeypatch) == "", "the press did not start a run"
    shape = (got.get("shapes") or {}).get("B3")
    assert shape is not None, f"the engine was not handed well B3: {got}"
    assert (shape["cx"], shape["cy"], shape["r"]) == pytest.approx((dragged["cx"], dragged["cy"], dragged["r"]))
    assert shape["detector"] == tsr.HAND_CIRCLE_DETECTOR


def test_segment_cells_does_not_blame_a_red_circle_when_the_well_was_found_but_left_unnamed(rig, monkeypatch):
    """Review 2026-10-20: the floor finder places the well, the which-well question is declined, and the reason
    said a red circle had been put there — a found, locked circle that dragging only pans."""
    _boxes(monkeypatch)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_clean_well_image(rig.tmp / "clean.tif")))
    _il.record_answer(rig.st, _il.ONE_WELL)          # no experiment open
    rig.layout = (_il.UNANSWERED, None)
    reason = _press_segment_cells_nucleus_seeded(rig, monkeypatch)
    assert _rgb(_one_row(rig)[0]) != tsr.HAND_CIRCLE_COLOUR, "control: the well was found"
    assert "no well is chosen" in reason and "red circle" not in reason, reason


def test_segment_cells_on_a_slide_names_the_slide_tools(rig, monkeypatch):
    _boxes(monkeypatch)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_refused_well_image(rig.tmp / "refused.tif")))
    _il.record_answer(rig.st, _il.SLIDE)
    rig.tw._chk_seg_by_region.setChecked(False)
    reason = _press_segment_cells_nucleus_seeded(rig, monkeypatch)
    assert getattr(rig.tw, "_slide_region_rows", []) == [], "a slide is given no red circle"
    assert "Place Boxes" in reason and "Place Circle by Hand" not in reason, reason
