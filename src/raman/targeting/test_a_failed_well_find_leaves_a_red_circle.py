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

Driven on the real ``TargetingWindow`` built offscreen and the real experiment controller.
"""
import numpy as np
import pytest
import tifffile

from raman.imaging import well_detection as wd
from raman.session import image_layout as _il
from raman.targeting import targeting_slide_regions as tsr
from raman.targeting.test_one_well_is_named_after_its_filed_well import (  # noqa: F401 - fixtures
    _app, _open_a_well, _record, _regions, _said, rig,
)

#: The finder's two refusals on Herb's real image of 2026-10-20, as the detector wrote them.
_HERBS_NOTES = [
    "The wells on this image do not agree on a size — only 31% of the circles found fit a radius of 664 px, "
    "and 60% is needed. Draw one circle on one well and press Find Wells again; the rest are the same size.",
    "The dark floor on this image is not a clean circle (78% overlap with a circle, 95% needed), so the well "
    "was not placed automatically. Draw one circle on the well and press Find Wells again.",
]


def _refused_well_image(path):
    """A dark well floor with a dark bar through it: the finder sees a floor that is not a clean disc
    (92% overlap, 95% needed) and refuses, with its circle at about (200, 200), radius about 160."""
    h, w = 400, 400
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.full((h, w), 30000, np.uint16)
    img[(yy - 200) ** 2 + (xx - 200) ** 2 < 150 ** 2] = 2000
    img[185:215, :] = 2000
    tifffile.imwrite(str(path), img)
    return str(path)


def _rgb(roi):
    return tuple(roi.pen.color().getRgb()[:3])


def _one_row(rig):
    rows = getattr(rig.tw, "_slide_region_rows", [])
    assert len(rows) == 1, f"expected one outline, got {len(rows)}"
    return rows[0]


def _boxes(monkeypatch):
    from raman.app import dialogs
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _o, msg, **_k: said.append(str(msg)))
    return said


def _refused_in_well(rig, well="B3"):
    """Well ``well`` of an experiment is open, and the image on screen is one the finder refuses."""
    _open_a_well(rig, well)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_refused_well_image(rig.tmp / "refused.tif")))
    _il.record_answer(rig.st, _il.ONE_WELL)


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


def test_the_one_well_words_keep_the_finders_facts_and_drop_its_draw_instruction():
    facts = tsr.one_well_facts(_HERBS_NOTES)
    assert facts == [
        "The wells on this image do not agree on a size — only 31% of the circles found fit a radius of 664 px, "
        "and 60% is needed.",
        "The dark floor on this image is not a clean circle (78% overlap with a circle, 95% needed), so the "
        "well was not placed automatically.",
    ], facts
    assert "Draw one circle" not in " ".join(facts)
    assert "red circle" in tsr.HAND_CIRCLE_SAID and "Segment Cells" in tsr.HAND_CIRCLE_SAID


# --- the finder hands back the circle it nearly accepted --------------------------------------------------

def test_a_refused_floor_hands_back_its_circle_as_the_best_guess(tmp_path):
    img = tifffile.imread(_refused_well_image(tmp_path / "r.tif"))
    ov = wd.overview_from_array(img)
    best = []
    assert wd.find_single_well(ov.image, stride=ov.stride, notes=[], best=best) is None
    assert len(best) == 1, best
    g = best[0]
    assert abs(g["cx"] - 200.0) < 15 and abs(g["cy"] - 200.0) < 15 and 120.0 < g["r"] < 190.0, g
    assert 0.0 < g["overlap"] < wd.SINGLE_WELL_MIN_IOU, g


def test_a_uniform_image_and_an_accepted_floor_give_no_best_guess(tmp_path):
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
    rig.tw._on_find_wells()
    roi, combo, row = _one_row(rig)
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR, _rgb(roi)
    assert roi.translatable is True and all(h.isVisible() for h in roi.getHandles()), "it must move at once"
    assert rig.tw._chk_unlock_wells.isChecked()
    w, h = (float(v) for v in roi.size())
    cx, cy = float(roi.pos()[0]) + w / 2.0, float(roi.pos()[1]) + h / 2.0
    assert abs(cx - 200.0) < 15 and abs(cy - 200.0) < 15 and w == h, (cx, cy, w, h)
    assert _regions(rig) == ["B3"] and combo.currentData() == "B3", "named after the well it is filed under"
    assert rig.st["slide_region_wells"]["B3"]["detector"] == tsr.HAND_CIRCLE_DETECTOR
    assert "placed by hand" in row._region_label.text()
    assert len(said) == 1, said
    assert "not a clean circle" in said[0] and tsr.HAND_CIRCLE_SAID in said[0], said[0]
    assert "Draw one circle" not in said[0] + _said(rig), "it must not ask for a tool that does not exist"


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
    from raman.targeting import targeting_segmentation as tseg
    monkeypatch.setattr(tseg, "_fls_loaded", lambda _st: True)
    combo = rig.tw._seg_model_combo
    combo.setCurrentIndex(combo.findData("nucleus_seeded"))
    seg_on = rig.tw._seg_input_combo          # the bright field, so no stain plane is read before the gate
    seg_on.setCurrentIndex(seg_on.findData("bf"))
    rig.tw._on_segment_cells_pressed()
    return rig.tw._lbl_seg_reason.text()


def test_segment_cells_with_no_well_puts_the_red_circle_and_stops_with_its_instruction(rig, monkeypatch):
    _boxes(monkeypatch)
    _refused_in_well(rig)
    reason = _press_segment_cells_nucleus_seeded(rig, monkeypatch)
    roi = _one_row(rig)[0]
    assert _rgb(roi) == tsr.HAND_CIRCLE_COLOUR and roi.translatable is True
    assert "red circle" in reason and "Segment Cells again" in reason, reason
    assert "Draw one circle" not in reason + _said(rig)
    assert not rig.st.get("mosaic_cells"), "nothing may be segmented before the circle is placed"


def test_segment_cells_then_uses_the_red_circle_as_placed(rig, monkeypatch):
    _boxes(monkeypatch)
    _refused_in_well(rig)
    _press_segment_cells_nucleus_seeded(rig, monkeypatch)
    reason = _press_segment_cells_nucleus_seeded(rig, monkeypatch)
    assert "red circle" not in reason and "could not be placed" not in reason, \
        f"the second press must get past the well gate, got: {reason}"
    assert len(rig.tw._slide_region_rows) == 1, "the operator's circle must not be replaced"
