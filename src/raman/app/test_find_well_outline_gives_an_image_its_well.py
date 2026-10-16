"""Find Well Outline is how an unfiled image gets its well (2026-10-16).

Until then the hidden "This Image Is" row did it: pressing it re-asked which well an image was whenever
none was filed — the way out after the which-well question was cancelled. Herb removed the row ("Images
moving forwards will always be a single cropped well"), so that job moved to Find Well Outline, and every
"choose its well" message now names it.

The rule that makes that true is narrow and easy to lose: in an experiment, an image that is NOT FILED is
asked its well again on every Find Well Outline, EVEN when its circle already carries a name. Before
2026-10-16 a carried name was kept without asking — right with no experiment open (there is nothing to
file), but in an experiment it left an unfiled image with no control that would file it, because its Save
refuses and the row that used to fix it is gone. A Cancel keeps the carried name: the question is put to
FILE the image, not to take the name away.

A mutation proof found this rule guarded by no unit test at all (only by the click-through flows), so these
drive it on the real window in a real experiment folder. The question itself is answered through
``image_layout_dialog.ask_layout``, the one function every route asks it through.
"""
import pytest

from raman.app.test_floppy_files_what_the_operator_said import _cropped_well
from raman.app.test_floppy_saves_the_experiment import _app, rig  # noqa: F401


def _circle(tw):
    from raman.app.gui_flows import _wl_circle
    return _wl_circle(tw)


def _answers(monkeypatch, *replies):
    """Answer the which-well question with ``replies`` in turn, and record every time it was put."""
    from raman.app import image_layout_dialog as _ild
    asked, queue = [], list(replies)
    monkeypatch.setattr(_ild, "ask_layout", lambda *a, **k: asked.append(k) or queue.pop(0))
    return asked


def _an_unfiled_image_whose_circle_carries(rig, tmp_path, monkeypatch, well):
    """An image in the experiment, filed under no well, its one circle named ``well`` by the operator in the
    Well panel's row — the state the rule is about. Built through the real panel: the first Find Well asks,
    is declined, and the operator then picks the well in the row."""
    from raman.session import image_layout as _il
    tw = rig.tw
    tw._apply_bf_loaded(tw._read_bf_arrays(_cropped_well(tmp_path / "unfiled well.tif")))
    asked = _answers(monkeypatch, (_il.UNANSWERED, None))
    tw._apply_found_wells([_circle(tw)])
    assert len(asked) == 1, "control: the first Find Well asks which well"
    combo = tw._slide_region_rows[0][1]
    combo.setCurrentIndex(combo.findData(well))
    assert combo.currentData() == well, "control: the operator named the circle in the row"
    assert _il.aimed_at_a_well(tw._state, rig.exp) is None, "control: the image is filed under no well"
    return tw


def test_find_well_outline_re_asks_an_unfiled_images_well_over_a_carried_name(rig, tmp_path, monkeypatch):
    from raman.session import image_layout as _il
    tw = _an_unfiled_image_whose_circle_carries(rig, tmp_path, monkeypatch, "C2")
    asked = _answers(monkeypatch, (_il.ONE_WELL, "B3"))
    tw._apply_found_wells([_circle(tw)])
    assert len(asked) == 1, "an unfiled image's well was not asked again because its circle carried a name"
    assert _il.aimed_at_a_well(tw._state, rig.exp) == "B3", "the answer did not file the image"
    assert tw._slide_region_rows[0][1].currentData() == "B3", "the circle is not named after the filed well"


def test_a_cancelled_re_ask_keeps_the_name_the_circle_carried(rig, tmp_path, monkeypatch):
    from raman.session import image_layout as _il
    tw = _an_unfiled_image_whose_circle_carries(rig, tmp_path, monkeypatch, "C2")
    asked = _answers(monkeypatch, (_il.UNANSWERED, None))
    tw._apply_found_wells([_circle(tw)])
    assert len(asked) == 1, "control: the question was put"
    assert tw._slide_region_rows[0][1].currentData() == "C2", (
        "a Cancel took away the name the operator had given the circle")


def test_a_filed_image_is_not_asked_again(rig, tmp_path, monkeypatch):
    """The other side of the rule: once the image IS filed, Find Well Outline names the circle after the
    filing and asks nothing — the question exists only for what is missing."""
    from raman.session import image_layout as _il
    tw = _an_unfiled_image_whose_circle_carries(rig, tmp_path, monkeypatch, "C2")
    _answers(monkeypatch, (_il.ONE_WELL, "B3"))
    tw._apply_found_wells([_circle(tw)])
    assert _il.aimed_at_a_well(tw._state, rig.exp) == "B3", "control: filed under B3"
    asked = _answers(monkeypatch)
    tw._apply_found_wells([_circle(tw)])
    assert asked == [], "a filed image was asked its well again"
    assert tw._slide_region_rows[0][1].currentData() == "B3"
