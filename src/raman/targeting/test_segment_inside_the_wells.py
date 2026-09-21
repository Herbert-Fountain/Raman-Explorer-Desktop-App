"""Segment Cells runs inside the wells Find Wells detected, named or not (notebook 2026-09-21, "Segment
Cells stays inside the wells Find Wells found").

What Herb saw on the 2026-09-20 culture array: Cellpose outlines all over the PDMS between the wells. The
per-well pass ("Segment each well separately") only runs over ``state["slide_regions"]``, and a circle
entered that map only once its row's well had been NAMED by hand. Find Wells named none, so after it the
checkbox was disabled and unticked, and Segment Cells quietly segmented the whole slide.

Driven through a REAL ``TargetingWindow`` on the synthetic slide of round wells that ``gui_flows`` writes
(``make_well_slide``), with the real detector, wherever the claim is about what the operator's press
does. Cellpose alone is stood in: the two segmentation engines are replaced by recorders, so a test can
tell which one ran and over which wells.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.session.experiment import plate_well_ids
from raman.targeting import targeting_slide_regions as tsr


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# ---- the pure rule: a circle's well from its grid position ----------------------------------------

def test_each_found_circle_is_named_by_its_grid_position():
    """Row A at the top, column 1 at the left, from the detector's own 0-based row and column. Probed
    with a row and a column that differ (row 2, column 4 is C5), so a swapped pair cannot pass."""
    found = [{"row": 0, "col": 0}, {"row": 0, "col": 2}, {"row": 1, "col": 0}, {"row": 2, "col": 4}]
    named, unnamed = tsr.grid_well_ids(found, {}, plate_well_ids())
    assert named == {0: "A1", 1: "A3", 2: "B1", 3: "C5"}
    assert unnamed == []


def test_a_name_the_operator_chose_is_kept_and_a_clash_with_it_is_left_unset_by_name():
    found = [{"row": 0, "col": 0}, {"row": 0, "col": 1}]
    # The operator's D6 on the first circle stands over its grid name, A1.
    named, unnamed = tsr.grid_well_ids(found, {0: "D6"}, plate_well_ids())
    assert named == {0: "D6", 1: "A2"} and unnamed == []
    # The operator's A1 sits on the SECOND circle: the first circle's grid name clashes with it.
    named, unnamed = tsr.grid_well_ids(found, {1: "A1"}, plate_well_ids())
    assert named == {1: "A1"}, "the operator's choice must stand, and the clashing circle stay unset"
    assert [i for i, _why in unnamed] == [0]
    assert "A1" in unnamed[0][1] and "another circle" in unnamed[0][1], unnamed


def test_two_circles_on_one_position_and_a_circle_off_the_grid_are_left_unset():
    found = [{"row": 0, "col": 0}, {"row": 0, "col": 0},        # two circles would both be A1
             {"row": 4, "col": 0}, {"row": 0, "col": 6},        # past D and past 6
             {"cx": 1.0, "cy": 1.0},                            # no grid position at all
             {"row": 1, "col": 1}]
    named, unnamed = tsr.grid_well_ids(found, {}, plate_well_ids())
    assert named == {5: "B2"}, "only the circle with a position of its own is named"
    why = dict(unnamed)
    assert sorted(why) == [0, 1, 2, 3, 4]
    assert "A1" in why[0] and "A1" in why[1], why
    assert all("off the grid" in why[i] for i in (2, 3, 4)), why


def test_a_position_whose_well_is_not_offered_is_left_unset():
    """A well already acquired in the experiment is not offered as a new destination, and naming a
    circle after it would be refused only later, at Save Slide Wells."""
    offered = [w for w in plate_well_ids() if w != "A2"]
    named, unnamed = tsr.grid_well_ids([{"row": 0, "col": 0}, {"row": 0, "col": 1}], {}, offered)
    assert named == {0: "A1"}
    assert [i for i, _why in unnamed] == [1] and "acquired" in unnamed[0][1], unnamed


# ---- the panel: Find Wells fills the combos --------------------------------------------------------

def test_a_second_find_wells_keeps_a_name_the_operator_chose(_app, monkeypatch):
    """Find Wells names by position; a well the operator then chose on a circle survives a re-run."""
    from raman.targeting.test_slide_wells_panel import _WELLS, _find_wells, _find_wells_again
    f, _cov, _host = _find_wells(_app, monkeypatch, expected=2)
    combos = [c for _r, c, _w in f._slide_region_rows]
    assert [c.currentData() for c in combos] == ["A1", "A2"], "control: named by position"
    combos[0].setCurrentIndex(combos[0].findData("D6"))          # the operator's own choice
    _find_wells_again(f, monkeypatch, [{**w, "cx": w["cx"] + 40.0} for w in _WELLS])
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["D6", "A2"], \
        "a second Find Wells overwrote the well the operator had chosen"
    assert sorted(f._state.get("slide_regions") or {}) == ["A2", "D6"]


def test_a_circle_whose_position_clashes_with_the_operators_choice_is_left_unset_and_named(
        _app, monkeypatch):
    from raman.targeting.test_slide_wells_panel import _WELLS, _find_wells, _find_wells_again
    f, _cov, _host = _find_wells(_app, monkeypatch, expected=2)
    first, second = [c for _r, c, _w in f._slide_region_rows]
    first.setCurrentIndex(first.findData(""))                    # "Choose a well"
    second.setCurrentIndex(second.findData("A1"))                # the operator calls the second A1
    f._logged.clear()
    _find_wells_again(f, monkeypatch, [{**w, "cx": w["cx"] + 40.0} for w in _WELLS])
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["", "A1"]
    said = [m for m in f._logged if "Well 1" in m and "A1" in m]
    assert said, "the circle left unset was not named: " + " | ".join(f._logged)
    assert "choose" in said[0].lower(), "and the operator must be told what to do: " + said[0]


def test_find_wells_leaves_a_circle_unset_when_its_positions_well_is_acquired(_app, monkeypatch):
    """What the combos OFFER is the list the grid names are checked against, not every plate id."""
    from raman.targeting.test_slide_wells_panel import _find_wells

    class _Exp:
        @staticmethod
        def well_status_of(wid):
            return "acquired" if wid == "A2" else "empty"

    f, _cov, _host = _find_wells(
        _app, monkeypatch, expected=2,
        before=lambda p: p._targeting_shared.update(get_experiment=lambda: _Exp()))
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["A1", ""]
    assert any("Well 2" in m and "A2" in m and "acquired" in m for m in f._logged), f._logged


# ---- the real window, on the synthetic slide of round wells ---------------------------------------

def _well_slide_window(tmp_path, monkeypatch):
    """A real TargetingWindow holding ``gui_flows.make_well_slide``'s 2 x 3 slide, Find Wells pressed
    with the REAL detector. Returns ``(tw, logged)``; every log line the window writes lands in
    ``logged``, and a modal warning fails the test instead of hanging it."""
    from raman.app import dialogs, gui_flows
    from raman.core import qt_worker
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    monkeypatch.setattr(dialogs, "warn", lambda _p, msg, *a, **k: pytest.fail(f"a pop-up: {msg}"))
    tw = _real_window()
    logged = []
    tw._log = lambda msg, color=None: logged.append(str(msg))
    path = gui_flows.make_well_slide(tmp_path / "wells.tif", rows=2, cols=3, r=60)
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    tw._slide_wells_shape_circles.setChecked(True)
    tw._slide_wells_expected.setValue(6)
    tw._on_find_wells()
    assert len(tw._slide_region_rows) == 6, "control: the detector found the six wells"
    return tw, logged


def _position_names(tw):
    """Each row's well by the circle's OWN centre — rows by y, columns by x — worked out here from the
    geometry rather than read from the detector's row/column, so the test does not grade the rule by
    the numbers the rule itself consumes."""
    centres = [(i, row._well_circle["cx"], row._well_circle["cy"])
               for i, (_roi, _c, row) in enumerate(tw._slide_region_rows)]
    mid_y = float(tw._state["bf_img"].shape[0]) / 2.0
    names = {}
    for letter, band in (("A", [c for c in centres if c[2] < mid_y]),
                         ("B", [c for c in centres if c[2] >= mid_y])):
        for k, (i, _x, _y) in enumerate(sorted(band, key=lambda c: c[1]), start=1):
            names[i] = f"{letter}{k}"
    return [names[i] for i in range(len(centres))]


def _record_engines(monkeypatch):
    """Replace both segmentation engines with recorders. Returns the call log."""
    from raman.imaging import segment_mosaic
    calls = []

    def _by_regions(image, regions, **kw):
        calls.append(("wells", sorted(regions)))
        return []

    def _whole(read_block, W, H, **kw):
        calls.append(("whole", (W, H)))
        return []

    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", _by_regions)
    monkeypatch.setattr(segment_mosaic, "run_segmentation_job", _whole)
    return calls


def test_find_wells_names_every_circle_by_its_position_on_the_well_slide(_app, tmp_path, monkeypatch):
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    want = _position_names(tw)
    assert sorted(want) == ["A1", "A2", "A3", "B1", "B2", "B3"], "control: the geometry is a 2 x 3 grid"
    assert [c.currentData() for _r, c, _w in tw._slide_region_rows] == want, \
        "each combo must hold the well at its circle's position"
    assert sorted(tw._state.get("slide_regions") or {}) == sorted(want), \
        "the circles must enter the split at once, with no naming left for the operator to do"
    chk = tw._chk_seg_by_region
    assert chk.isEnabled() and chk.isChecked() and chk.text() == "Segment each well separately", \
        (chk.text(), chk.isEnabled(), chk.isChecked())
    assert any("row A at the top" in m for m in logged), logged


def test_segment_cells_segments_the_named_wells_and_names_the_circle_it_skipped(
        _app, tmp_path, monkeypatch):
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    combo = tw._slide_region_rows[2][1]
    skipped = combo.currentData()
    combo.setCurrentIndex(combo.findData(""))                    # the operator unsets the third circle
    calls = _record_engines(monkeypatch)
    logged.clear()
    tw._on_segment_mosaic()
    named = sorted(set(_position_names(tw)) - {skipped})
    assert calls == [("wells", named)], f"the named wells, and only them: {calls}"
    said = [m for m in logged if "Well 3" in m]
    assert said, "the circle that was not segmented must be named: " + " | ".join(logged)
    assert "no well is chosen" in said[0] and "Segment Cells" in said[0], said[0]


def test_segment_cells_on_circles_with_no_well_chosen_says_what_to_do_on_this_slide(
        _app, tmp_path, monkeypatch):
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    for _r, combo, _w in tw._slide_region_rows:
        combo.setCurrentIndex(combo.findData(""))
    chk = tw._chk_seg_by_region
    assert not (tw._state.get("slide_regions") or {}), "control: no circle names a well now"
    assert chk.isEnabled() and chk.isChecked(), \
        "with circles on the slide the box must not fall back to a whole-slide pass on its own"
    assert chk.text() == "Segment each well separately", chk.text()
    calls = _record_engines(monkeypatch)
    logged.clear()
    tw._on_segment_mosaic()
    assert calls == [], f"nothing may be segmented: {calls}"
    said = " | ".join(logged)
    assert "Find Wells" in said and "circle" in said and "Segment Cells" in said, said
    assert "coverslip" not in said.lower(), "a slide of circles is not a slide of coverslips: " + said


def test_segmenting_the_whole_slide_of_wells_warns_the_cells_on_the_pdms_will_be_excluded(
        _app, tmp_path, monkeypatch):
    """A cell found on the PDMS is excluded as "outside_wells" and never exported (notebook 2026-09-21,
    "A cell outside every well is excluded"), so the warning says so. Before that exclusion was merged the
    line read "they would be exported as targets", which was true then; kept after the merge, it would
    tell the operator the opposite of what the export does (on the real culture array 749 PDMS cells are
    excluded and none exported)."""
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    calls = _record_engines(monkeypatch)
    tw._chk_seg_by_region.setChecked(False)                      # the operator unticks it
    logged.clear()
    tw._on_segment_mosaic()
    assert [c[0] for c in calls] == ["whole"], calls
    said = [m for m in logged if "outside the wells" in m]
    assert len(said) == 1, " | ".join(logged)
    assert ("cells outside the wells will be found on the PDMS too, and they will be excluded from "
            "export") in said[0], said[0]
    assert "would be exported" not in said[0], "the export excludes them; it must not say otherwise: " \
        + said[0]
    # the control: ticked, nothing about the PDMS is said
    tw._chk_seg_by_region.setChecked(True)
    logged.clear()
    tw._on_segment_mosaic()
    assert not [m for m in logged if "outside the wells" in m], logged


def test_segmenting_a_slide_without_wells_says_nothing_about_wells(_app, tmp_path, monkeypatch):
    """The whole-slide note is for a slide of wells. A plain image gets the ordinary run, silently."""
    import tifffile
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    monkeypatch.setattr(dialogs, "warn", lambda _p, msg, *a, **k: pytest.fail(f"a pop-up: {msg}"))
    tw = _real_window()
    logged = []
    tw._log = lambda msg, color=None: logged.append(str(msg))
    path = tmp_path / "plain.tif"
    tifffile.imwrite(str(path), np.full((64, 96), 1000, np.uint16))
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    calls = _record_engines(monkeypatch)
    tw._on_segment_mosaic()
    assert [c[0] for c in calls] == ["whole"]
    assert not [m for m in logged if "outside the wells" in m], logged


def test_one_progress_dialog_counts_the_wells_and_never_vanishes_between_them(_app, tmp_path, monkeypatch):
    """Herb, 2026-09-21: with "Segment each well separately" the progress pop-up appeared and
    disappeared for every well. One QProgressDialog was built for the whole run, but it hides itself
    whenever its bar reaches the maximum (Qt's autoReset/autoClose), and the bar counted the BLOCKS of
    the current well — so it reached 100% at the end of every well, vanished, and reappeared on the
    next well's first block (minimumDuration is 0). The dialog must stay up for the whole run, and the
    bar must count WELLS completed.
    """
    from qtpy.QtWidgets import QProgressDialog

    from raman.app import dialogs
    from raman.imaging import segment_mosaic
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    wells = sorted(tw._state.get("slide_regions") or {})
    assert len(wells) == 6, f"control: the stand-in slide holds six named wells, got {wells}"

    made, resets, seen = [], [], []
    real_make = dialogs.make_progress

    def _make(*a, **k):
        d = real_make(*a, **k)
        real_reset = d.reset
        d.reset = lambda: (resets.append(d.value()), real_reset())[1]   # reset() is what hides it
        made.append(d)
        return d
    monkeypatch.setattr(dialogs, "make_progress", _make)

    def _by_regions(image, regions, *, progress=None, on_region=None, **kw):
        order = sorted(regions)
        for i, w in enumerate(order, 1):
            for done in (1, 2, 3):                 # each well's own blocks, restarting per well
                progress(done, 3)
                d = made[-1]
                seen.append((w, done, d.value(), d.maximum(), d.labelText()))
            on_region(w, i, len(order), 7)
            d = made[-1]
            seen.append((w, "done", d.value(), d.maximum(), d.labelText()))
        return []
    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", _by_regions)

    tw._on_segment_mosaic()

    assert len(made) == 1, f"one dialog for the whole run, not {len(made)}"
    d = made[0]
    assert isinstance(d, QProgressDialog)
    assert not d.autoReset() and not d.autoClose(), \
        "a bar that reaches its maximum must not take the dialog down mid-run"
    assert resets == [] or len(resets) == 1, \
        f"the dialog was reset (hidden) {len(resets)} time(s) during the run: at values {resets}"
    # the bar counts WELLS: it never goes backwards, and it is full only when the last well is done
    values = [v for _w, _b, v, _m, _l in seen]
    assert values == sorted(values), f"the bar went backwards between wells: {values}"
    finals = [(w, v, m) for w, b, v, m, _l in seen if b == "done"]
    for i, (w, v, m) in enumerate(finals, 1):
        assert v * len(wells) == m * i, f"after {w} ({i} of {len(wells)} done) the bar read {v}/{m}"
    labels = [l for w, b, _v, _m, l in seen if b == "done"]
    assert "3 of 6" in labels[2] and "well" in labels[2].lower(), labels[2]
    assert "coverslip" not in " ".join(l for *_x, l in seen).lower(), "these are wells, not coverslips"
    said = " | ".join(logged)
    assert "coverslip" not in said.lower(), "the log names wells on a slide of wells: " + said


def _outline_state(tw):
    """Per outline: can the body be dragged, and can its edge be grabbed to resize it."""
    return [(bool(roi.translatable), any(h.isVisible() for h in roi.getHandles()))
            for roi, _c, _r in tw._slide_region_rows]


def test_the_well_outlines_lock_when_segmentation_starts_and_a_new_image_unlocks_them(
        _app, tmp_path, monkeypatch):
    """Herb, 2026-09-21: a click-and-drag inside a well moved its outline, unintentionally. Once
    segmentation has started the outlines must stay put — a drag inside a well pans the image instead
    (pyqtgraph ignores a drag on an ROI that is not ``translatable``, and the view takes it) — while an
    operator who MEANS to adjust one can still unlock them. A new image starts unlocked: a lock carried
    over from the previous slide would freeze circles nobody has segmented under.
    """
    from raman.app import gui_flows
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    lock = tw._chk_lock_wells
    assert lock.text() == "Lock Well Outlines", lock.text()
    # the control: freshly found, every outline can be moved and resized
    assert not lock.isChecked()
    assert _outline_state(tw) == [(True, True)] * 6, _outline_state(tw)

    _record_engines(monkeypatch)
    tw._on_segment_mosaic()
    assert lock.isChecked(), "segmentation has started: the outlines must lock"
    assert _outline_state(tw) == [(False, False)] * 6, \
        f"a locked outline can still be dragged or resized: {_outline_state(tw)}"
    assert any("locked" in m.lower() for m in logged), "the operator is told the outlines locked"

    # an outline added while locked comes in locked
    tw._add_region_box(circle={"cx": 50.0, "cy": 50.0, "r": 20.0})
    assert _outline_state(tw)[-1] == (False, False), "a new outline ignored the lock"

    # the operator MEANS to adjust one: unticking unlocks every outline
    lock.setChecked(False)
    assert all(s == (True, True) for s in _outline_state(tw)), _outline_state(tw)

    # lock again, then load a NEW image: it starts unlocked
    lock.setChecked(True)
    path = gui_flows.make_well_slide(tmp_path / "second.tif", rows=2, cols=3, r=60)
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    assert not lock.isChecked(), "the previous slide's lock reached a new image"


def test_a_drag_on_a_locked_outline_goes_to_the_image_not_the_outline(_app, tmp_path, monkeypatch):
    """The lock is only as good as pyqtgraph's reading of it, so drive pyqtgraph's own drag handler with
    the start of a plain left-button drag: an unlocked outline takes the drag (it would move), a locked
    one ignores it — and an ignored drag is what the view then pans with."""
    from qtpy.QtCore import QPointF, Qt
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    roi = tw._slide_region_rows[0][0]

    class _Drag:
        def __init__(self):
            self.ignored = self.accepted = False
        def isStart(self): return True
        def isFinish(self): return False
        def button(self): return Qt.MouseButton.LeftButton
        def modifiers(self): return Qt.KeyboardModifier.NoModifier
        def ignore(self): self.ignored = True
        def accept(self): self.accepted = True
        def scenePos(self): return QPointF(0.0, 0.0)
        def buttonDownScenePos(self, *_a): return QPointF(0.0, 0.0)
        def lastScenePos(self): return QPointF(0.0, 0.0)
        def pos(self): return QPointF(0.0, 0.0)
        def buttonDownPos(self, *_a): return QPointF(0.0, 0.0)

    free = _Drag()
    roi.mouseDragHandler.mouseDragEvent(free)
    assert not free.ignored, "control: an unlocked outline takes a drag"
    tw._chk_lock_wells.setChecked(True)
    held = _Drag()
    roi.mouseDragHandler.mouseDragEvent(held)
    assert held.ignored and not held.accepted, "a locked outline took the drag instead of passing it on"
