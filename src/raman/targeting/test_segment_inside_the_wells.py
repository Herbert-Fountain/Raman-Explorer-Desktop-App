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
        folder = "/experiments/Plate A.rexp"       # an experiment folder: only it has acquired wells

        @staticmethod
        def well_status_of(wid):
            return "acquired" if wid == "A2" else "empty"

    f, _cov, _host = _find_wells(
        _app, monkeypatch, expected=2,
        before=lambda p: p._targeting_shared.update(get_experiment=lambda: _Exp()))
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["A1", ""]
    assert any("Well 2" in m and "A2" in m and "acquired" in m for m in f._logged), f._logged


# ---- the real window, on the synthetic slide of round wells ---------------------------------------

def _well_slide_window(tmp_path, monkeypatch, before=None):
    """A real TargetingWindow holding ``gui_flows.make_well_slide``'s 2 x 3 slide, Find Wells pressed
    with the REAL detector. Returns ``(tw, logged)``; every log line the window writes lands in
    ``logged``, and a modal warning fails the test instead of hanging it. ``before(tw)`` runs after the
    image is loaded and before Find Wells is pressed — what the operator does to the view first."""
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
    if before is not None:
        before(tw)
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


# ---- the names follow the view the operator is looking at ------------------------------------------
#
# The verifier, 2026-09-21, on the real culture array: Find Wells named by the IMAGE grid whatever the
# view showed. Mirrored (which the app offers because the Keyence image is mirrored against the stage),
# 12 of 15 names differed from where their circles are drawn and the top-left circle was A5; rotated
# 90°, 14 of 15 differed. The log still said "row A at the top and column 1 at the left".

def _screen_names(tw):
    """Each row's well by where the canvas DRAWS its circle — the centre mapped through the real
    ViewBox (mirror, flip) and the real QGraphicsView (the 90° turns) — rows by on-screen y (top = A),
    columns by on-screen x (left = 1). Read off the drawing, not off the rule under test."""
    from qtpy.QtCore import QPointF
    vb = tw._plot.getViewBox()
    pts = []
    for i, (_roi, _c, row) in enumerate(tw._slide_region_rows):
        c = row._well_circle
        p = tw._plot.mapFromScene(vb.mapViewToScene(QPointF(float(c["cx"]), float(c["cy"]))))
        pts.append((i, float(p.x()), float(p.y())))

    def _bands(axis):
        # A gap over half the widest one starts a new band: row pitch is ~2.6 radii, jitter a pixel.
        s = sorted(pts, key=lambda p: p[axis])
        cut = 0.5 * max(b[axis] - a[axis] for a, b in zip(s, s[1:]))
        band, out = 0, {}
        for k, p in enumerate(s):
            band += 1 if k and p[axis] - s[k - 1][axis] > cut else 0
            out[p[0]] = band
        return out
    rows, cols = _bands(2), _bands(1)
    return [f"{'ABCD'[rows[i]]}{cols[i] + 1}" for i in range(len(pts))]


def _orient(flip_h=False, flip_v=False, turns=0):
    """The operator's own orientation controls: the two checkable buttons, and the Rotate 90° slot."""
    def _do(tw):
        tw._btn_flip_h.setChecked(flip_h)
        tw._btn_flip_v.setChecked(flip_v)
        for _ in range(turns):
            tw._on_rotate()
    return _do


@pytest.mark.parametrize("flip_h, flip_v, turns", [
    (False, False, 0), (True, False, 0), (False, True, 0), (False, False, 1), (False, False, 2),
    (False, False, 3), (True, False, 1)])
def test_find_wells_names_each_circle_where_the_view_draws_it(
        _app, tmp_path, monkeypatch, flip_h, flip_v, turns):
    tw, logged = _well_slide_window(tmp_path, monkeypatch, before=_orient(flip_h, flip_v, turns))
    assert (bool(tw._state.get("view_flip_h")), bool(tw._state.get("view_flip_v")),
            int(tw._state.get("view_rot") or 0)) == (flip_h, flip_v, 90 * turns), "control: the view"
    want = _screen_names(tw)
    if not (flip_h or flip_v or turns):
        assert want == _position_names(tw), "control: unturned, the drawing IS the image grid"
    got = [c.currentData() for _r, c, _w in tw._slide_region_rows]
    assert got == want, f"named {got}, but the circles are drawn as {want}"
    said = [m for m in logged if m.startswith("Found 6 well(s)")]
    assert said and "row A at the top" in said[0], logged
    if flip_h or flip_v or turns:
        assert "as the image is shown" in said[0], "the log must say whose top and left it means"
    for on, words in ((flip_h, "mirrored left to right"), (flip_v, "flipped top to bottom"),
                      (turns, f"turned {90 * turns}°")):
        assert (words in said[0]) == bool(on), f"the log must say the view is {words} exactly when it is"


def test_shown_grid_turns_the_detectors_grid_the_way_the_view_does():
    """The pure rule, probed at one corner and one inner position with distinct row and column so a
    swapped pair cannot pass. Image grid 2 rows x 3 columns; a quarter turn is clockwise, as
    ``QGraphicsView.rotate`` turns the canvas."""
    found = [{"row": 0, "col": 0}, {"row": 1, "col": 1}, {"cx": 1.0},
             {"row": 1, "col": 2}]                  # the far corner: the grid is 2 x 3
    for view, dims, corner, inner in (
            ((False, False, 0), (2, 3), (0, 0), (1, 1)),
            ((True, False, 0), (2, 3), (0, 2), (1, 1)),
            ((False, True, 0), (2, 3), (1, 0), (0, 1)),
            ((False, False, 90), (3, 2), (0, 1), (1, 0)),
            ((False, False, 180), (2, 3), (1, 2), (0, 1)),
            ((False, False, 270), (3, 2), (2, 0), (1, 1)),
            ((True, False, 90), (3, 2), (2, 1), (1, 0))):
        shown, n_rows, n_cols = tsr.shown_grid(found, *view)
        assert (n_rows, n_cols) == dims, view
        assert (shown[0]["row"], shown[0]["col"]) == corner, view
        assert (shown[1]["row"], shown[1]["col"]) == inner, view
        assert "row" not in shown[2], "a circle with no grid position keeps none"
    assert found[0] == {"row": 0, "col": 0}, "the detector's own record is not rewritten"


def test_a_view_that_stands_the_wells_in_more_rows_than_a_to_d_names_none_and_says_what_to_do(
        _app, monkeypatch):
    """Five wells in a row, turned a quarter: five rows on screen, and the plate has four. Any name would
    be a guess in a frame the operator is not looking at, so none is given, and the log says why."""
    from raman.targeting.test_slide_wells_panel import _WELLS, _find_wells
    five = [{**_WELLS[0], "cx": 4000.0 + 7000.0 * k, "row": 0, "col": k} for k in range(5)]
    f, _cov, _host = _find_wells(_app, monkeypatch, wells=five, expected=5)
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["A1", "A2", "A3", "A4", "A5"], \
        "control: unturned, the row of five is named"
    f, _cov, _host = _find_wells(_app, monkeypatch, wells=five, expected=5, state={"view_rot": 90})
    assert len(f._slide_region_rows) == 5, "every circle is still placed"
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == [""] * 5
    assert not (f._state.get("slide_regions") or {})
    said = [m for m in f._logged if "5 rows" in m]
    assert said, "the operator must be told why no well was named: " + " | ".join(f._logged)
    assert "Find Wells again" in said[0] and "choose" in said[0].lower(), said[0]
    assert not any("Each circle is given the well" in m for m in f._logged), \
        "the log must not claim a naming that was not made"


def test_find_wells_again_after_turning_the_view_renames_what_it_named_and_keeps_the_operators(
        _app, monkeypatch):
    """A name Find Wells gave is not the operator's choice. Mirroring the view and pressing Find Wells
    again has to rename those circles for the new view — it used to carry every one of them over as
    "the wells you had already chosen" — while a well the operator DID choose still stands."""
    from raman.targeting.test_slide_wells_panel import _WELLS, _find_wells, _find_wells_again
    f, _cov, _host = _find_wells(_app, monkeypatch, expected=2)
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["A1", "A2"], "control"
    f._state["view_flip_h"] = True
    f._logged.clear()
    _find_wells_again(f, monkeypatch, _WELLS)
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["A2", "A1"], \
        "mirrored, the left-hand circle on screen is the second one"
    assert not any("Kept the wells you had already chosen" in m for m in f._logged), f._logged

    first = f._slide_region_rows[0][1]
    first.setCurrentIndex(first.findData("D6"))                   # now the operator chooses one
    f._state["view_flip_h"] = False
    f._logged.clear()
    _find_wells_again(f, monkeypatch, _WELLS)
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["D6", "A2"]
    assert any("Kept the wells you had already chosen" in m and "D6" in m for m in f._logged), f._logged
    # ...and it is still the operator's on the press after that: carrying it must not turn it into a
    # name Find Wells gave, or the next turn of the view would rename it.
    f._state["view_flip_h"] = True
    _find_wells_again(f, monkeypatch, _WELLS)
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["D6", "A1"]


# ---- each outline carries its well on the image ----------------------------------------------------

def _drawn_name(roi):
    """The text item this outline carries, or ``None``."""
    from qtpy.QtWidgets import QGraphicsSimpleTextItem
    found = [it for it in roi.childItems() if isinstance(it, QGraphicsSimpleTextItem)]
    assert len(found) <= 1, "one name per outline"
    return found[0] if found else None


def test_each_outline_carries_its_well_on_the_image_and_follows_the_combo(_app, monkeypatch):
    from qtpy.QtWidgets import QGraphicsItem
    from raman.targeting.test_slide_wells_panel import _find_wells
    f, _cov, _host = _find_wells(_app, monkeypatch, expected=2)
    items = [_drawn_name(roi) for roi, _c, _w in f._slide_region_rows]
    assert all(it is not None for it in items), "every outline must carry its well"
    assert [it.text() for it in items] == ["A1", "A2"]
    for (roi, _c, _w), it in zip(f._slide_region_rows, items):
        size = roi.size()
        assert (it.pos().x(), it.pos().y()) == pytest.approx((size[0] / 2.0, size[1] / 2.0)), \
            "the name sits at the outline's centre"
        assert it.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, \
            "upright and readable however the view is mirrored, turned or zoomed"
    combo = f._slide_region_rows[1][1]
    combo.setCurrentIndex(combo.findData("C4"))
    assert _drawn_name(f._slide_region_rows[1][0]).text() == "C4", "the name follows the combo"
    combo.setCurrentIndex(combo.findData(""))
    assert _drawn_name(f._slide_region_rows[1][0]).text() == "No well"


def test_the_drawn_name_sits_on_its_circle_on_screen_and_reads_upright(_app, tmp_path, monkeypatch):
    """The rendered check: mirrored and turned, each name's centre on screen is its circle's centre on
    screen, and the name is drawn neither mirrored nor turned."""
    from qtpy.QtCore import QPointF
    tw, _logged = _well_slide_window(tmp_path, monkeypatch, before=_orient(True, False, 1))
    vb = tw._plot.getViewBox()
    vb.updateMatrix()                                # what a paint would do; the offscreen view never paints
    for roi, combo, row in tw._slide_region_rows:
        it = _drawn_name(roi)
        assert it is not None and it.text() == combo.currentData()
        dt = it.deviceTransform(tw._plot.viewportTransform())
        c = row._well_circle
        want = tw._plot.mapFromScene(vb.mapViewToScene(QPointF(float(c["cx"]), float(c["cy"]))))
        at = dt.map(it.boundingRect().center())
        assert (at.x(), at.y()) == pytest.approx((want.x(), want.y()), abs=1.5), combo.currentData()
        assert (dt.m11(), dt.m12(), dt.m21(), dt.m22()) == pytest.approx((1.0, 0.0, 0.0, 1.0)), \
            "the name is drawn mirrored or turned"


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
    next well's first block (minimumDuration is 0). The dialog must stay up for the whole run.

    Herb, 2026-10-21: the bar is BUSY from start to end and the label names the well and the step — a
    bar counting wells was full, "about 0s left", with the finishing work still to do. So the count of
    wells is in the label ("Well A3 (3 of 6)"), never in the bar.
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
    # the bar is busy throughout; the label names the well being segmented, and counts them
    assert all(m == 0 for _w, _b, _v, m, _l in seen), f"the bar left busy: {[s[3] for s in seen]}"
    during = [(w, l) for w, b, _v, _m, l in seen if b != "done"]
    for i, w in enumerate(wells, 1):
        assert all(f"Well {w} ({i} of 6)" in l for ww, l in during if ww == w), \
            [l for ww, l in during if ww == w]
    assert all("left" not in l and "%" not in l for _w, l in during), during
    assert all(f"block {b + 1} of 3" in l for _w, b, _v, _m, l in seen if b in (1, 2)), during
    assert "coverslip" not in " ".join(l for *_x, l in seen).lower(), "these are wells, not coverslips"
    said = " | ".join(logged)
    assert "coverslip" not in said.lower(), "the log names wells on a slide of wells: " + said


def _outline_state(tw):
    """Per outline: can the body be dragged, and can its edge be grabbed to resize it."""
    return [(bool(roi.translatable), any(h.isVisible() for h in roi.getHandles()))
            for roi, _c, _r in tw._slide_region_rows]


def test_well_outlines_are_locked_when_found_and_unlocking_is_the_deliberate_act(
        _app, tmp_path, monkeypatch):
    """Herb, 2026-09-21: a click-and-drag inside a well moved its outline, unintentionally — so a locked
    outline pans the image instead (pyqtgraph ignores a drag on an ROI that is not ``translatable``, and
    the view takes it). Herb, 2026-10-16: LOCKED BY DEFAULT — "the well outline is locked as soon as it is
    generated and the user must click Unlock Well Outline to move it".

    So the contract, in the order an operator meets it: an outline arrives locked; ticking Unlock is the
    one way to move it; generating outlines again locks them again, whatever was ticked; Segment Cells
    starting locks an outline left unlocked, and says so; a new image starts locked.
    """
    from raman.app import gui_flows
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    unlock = tw._chk_unlock_wells
    assert not hasattr(tw, "_chk_lock_wells"), "the old LOCK control would now mean the opposite"
    # freshly found: locked, and the control says how to change that
    assert not unlock.isChecked()
    assert tw._well_outlines_locked()
    assert _outline_state(tw) == [(False, False)] * 6, \
        f"a freshly found outline can be dragged or resized: {_outline_state(tw)}"

    # the operator MEANS to adjust one: ticking Unlock frees every outline
    unlock.setChecked(True)
    assert _outline_state(tw) == [(True, True)] * 6, _outline_state(tw)
    # ...and an outline added while unlocked comes in unlocked, following the control
    tw._add_region_box(circle={"cx": 50.0, "cy": 50.0, "r": 20.0})
    assert _outline_state(tw)[-1] == (True, True), "a new outline ignored the Unlock"

    # Segment Cells over an outline left unlocked locks it, and says so
    _record_engines(monkeypatch)
    tw._on_segment_mosaic()
    assert not unlock.isChecked(), "segmentation has started: the outlines must lock"
    assert all(s == (False, False) for s in _outline_state(tw)), \
        f"a locked outline can still be dragged or resized: {_outline_state(tw)}"
    assert any("locked" in m.lower() for m in logged), "the operator is told the outlines locked"

    # unlock again, then load a NEW image: it starts locked
    unlock.setChecked(True)
    path = gui_flows.make_well_slide(tmp_path / "second.tif", rows=2, cols=3, r=60)
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    assert not unlock.isChecked(), "an Unlock reached a new image"
    assert tw._well_outlines_locked()


def test_finding_the_outlines_again_locks_them_whatever_was_ticked(_app, tmp_path, monkeypatch):
    """"Locked as soon as it is generated": an Unlock left ticked from adjusting the LAST outline must not
    leave the next one loose. Driven through the real Find Wells press (the detector stubbed, the worker
    inline), so this is the outline the operator actually gets."""
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    tw._chk_unlock_wells.setChecked(True)
    assert _outline_state(tw) == [(True, True)] * 6, "control: Unlock frees the outlines"
    tw._on_find_wells()                          # the real detector again, the worker inline
    assert not tw._chk_unlock_wells.isChecked(), "Find Wells left the Unlock ticked"
    assert tw._slide_region_rows and all(s == (False, False) for s in _outline_state(tw)), \
        f"a freshly generated outline arrived unlocked: {_outline_state(tw)}"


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

    tw._chk_unlock_wells.setChecked(True)        # locked by default (2026-10-16): unlock it first
    free = _Drag()
    roi.mouseDragHandler.mouseDragEvent(free)
    assert not free.ignored, "control: an unlocked outline takes a drag"
    tw._chk_unlock_wells.setChecked(False)
    held = _Drag()
    roi.mouseDragHandler.mouseDragEvent(held)
    assert held.ignored and not held.accepted, "a locked outline took the drag instead of passing it on"


def test_a_one_well_panel_prints_none_of_the_slides_summary(_app, tmp_path, monkeypatch):
    """Herb, 2026-10-16: "a lot of unnecessary text in this Well panel". The slide's summary — "N well(s)
    measured — … across", "one radius for every well — the detector sizes the slide", "N coverslip(s)
    drawn" and the routine "Pixel size in force" line — describes a slide, not a single cropped well, so a
    one-well panel prints none of it. The SAME window answered as a slide prints it, which is the control:
    without it, a summary that simply never rendered would pass this test."""
    from raman.session import image_layout as _il
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    lbl = tw._slide_regions_summary_lbl

    _il.record_answer(tw._state, _il.SLIDE)                    # control: a slide says it all
    tw._refresh_slide_regions_summary()
    assert "measured" in lbl.text() and not lbl.isHidden(), f"control: the slide summary is gone: {lbl.text()!r}"

    _il.record_answer(tw._state, _il.ONE_WELL)
    tw._refresh_slide_regions_summary()
    for slide_words in ("measured", "coverslip", "one radius", "Pixel size in force", "No pixel size"):
        assert slide_words not in lbl.text(), f"a one-well panel says {slide_words!r}: {lbl.text()!r}"
    assert lbl.isHidden() or not lbl.text().strip(), "an empty summary line is left in the panel"


def test_a_one_well_panel_shows_no_slide_landmark_warning(_app, tmp_path, monkeypatch):
    """"No landmark inside: A1. Place at least one landmark on each coverslip so its scale is measured, not
    extrapolated across the slide" — slide wording, and on a fresh single well it showed in RED before
    anything was segmented, when landmarks come later in Herb's sequence (2026-10-16). A one-well image's
    extrapolation is limited at the export instead. The same window answered as a slide, with no landmarks
    placed, still warns: that is the control, so a warning that simply never fired would fail here."""
    from raman.session import image_layout as _il
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    cov = tw._slide_regions_coverage_lbl
    # The table always holds its empty rows (L1-L4, no pixel); "placed" means a row with a pixel.
    assert not any(lm.get("pixel") for lm in (tw._state.get("landmarks") or [])),         "control: no landmark is placed"

    _il.record_answer(tw._state, _il.SLIDE)
    tw._refresh_slide_regions_summary()
    assert not cov.isHidden() and "No landmark inside" in cov.text(), f"control: {cov.text()!r}"

    _il.record_answer(tw._state, _il.ONE_WELL)
    tw._refresh_slide_regions_summary()
    assert cov.isHidden(), f"a one-well panel shows the slide's landmark warning: {cov.text()!r}"
