"""The Slide Wells panel: the pure helpers, the circles, and the two bugs that lose a well silently.

Kept apart from test_targeting_window.py because every test here is about ONE panel, and that file is
already 5,000 lines. The panel-PLACEMENT guards stay there, beside the identical guard for the
rectangles version that this panel grew out of.
"""
import pytest
from qtpy.QtWidgets import QApplication

from raman.targeting import targeting_slide_regions as tsr


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# ---- the pure helpers ---------------------------------------------------------------------------

def test_a_well_named_twice_is_refused_not_collapsed():
    """Two rows naming one well used to COLLAPSE into a single dict entry with no message, so the
    operator's other box vanished and its cells went to a well they never assigned it to."""
    regions, dupes = tsr.regions_from_rows([("A2", (0, 0, 10, 10)),
                                            ("A4", (20, 0, 10, 10)),
                                            ("A2", (40, 0, 10, 10))])
    assert dupes == ["A2"]
    assert sorted(regions) == ["A4"], "a well named twice must be left OUT, not resolved to one box"
    assert regions["A4"] == (20.0, 0.0, 10.0, 10.0)


def test_an_unnamed_row_is_simply_not_a_region_yet():
    regions, dupes = tsr.regions_from_rows([("", (0, 0, 10, 10)), ("A2", (20, 0, 10, 10))])
    assert sorted(regions) == ["A2"] and dupes == []


def test_circle_bounds_let_the_centre_sit_outside_the_frame():
    """pyqtgraph's ROI.translate CLAMPS a drag to maxBounds. With the rectangles' QRectF(0,0,W,H) a
    frame-clipped well can never be dragged onto its own wall, and 5 of the 18 real wells are clipped."""
    x, y, w, h = tsr.circle_bounds((50000.0, 24933.0), 6560.0)
    assert (x, y) == (-6560.0, -6560.0)
    assert (w, h) == (50000.0 + 2 * 6560.0, 24933.0 + 2 * 6560.0)
    # the centre of a circle pushed hard against the padded corner is OUTSIDE the frame
    assert x + 6560.0 / 2.0 < 0.0


def test_a_grid_bigger_than_the_plate_is_refused_by_name():
    """pointlist_results._WELL_RE is ^([A-D][1-6])__ : a well outside A1..D6 files its returned
    spectra under NO well instead of raising, so the grid is refused where it is still fixable."""
    assert tsr.grid_refusal(3, 6) is None
    assert tsr.grid_refusal(4, 6) is None
    msg = tsr.grid_refusal(5, 6)
    assert msg and "A1" in msg and "D6" in msg and "5 x 6" in msg
    assert tsr.grid_refusal(4, 7) is not None


def test_a_fixed_radius_says_check_this_fit_and_a_measured_one_states_its_wall_distance():
    """The verdict states the number it prints instead of calling it good, because nothing gates it.

    Under the previous engine a returned fit had passed ``ACCEPT_RMS_FRAC`` — a wall RMS under 2% of the
    radius — so "fit good" was a claim the detector had actually made. The generalising engine pins every
    circle to the slide's one radius and REPORTS that circle's residual against the measured rim; it
    never gates it. On the real 18-well slide those residuals run 47–425 px against a radius of 3,204 px
    — up to 13% of it, against the 2% the phrase was written for — and those rows still read "Well N  6,408 px  fit good" with the number that contradicts it in the
    tooltip — the interface asserting a quality it no longer checks, on the very number the operator uses
    to decide whether to drag the circle. What must still be acted on is a circle nothing measured.
    """
    verdict, why = tsr.fit_verdict({"rms_px": 424.7, "inlier_frac": 0.97, "radius_fixed": False})
    assert verdict != "fit good", "an ungated residual must not be labelled good"
    assert verdict == "wall measured" and "424.7" in why and "97" in why
    verdict, why = tsr.fit_verdict({"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False})
    assert verdict == "wall measured" and "16.8" in why and "99" in why
    verdict, why = tsr.fit_verdict({"rms_px": 41.2, "inlier_frac": 0.62, "radius_fixed": True})
    assert verdict == "check this fit" and "consensus" in why
    assert tsr.fit_verdict({})[0] == "check this fit", "no fit record is not a good fit"
    assert tsr.fit_verdict({"rms_px": None, "inlier_frac": None, "radius_fixed": False})[0] \
        == "check this fit", "a fit with no numbers cannot be called good"


def test_the_fit_verdict_tells_a_hand_placed_circle_from_a_consensus_refit():
    """An edited circle's fit numbers are cleared, so "no numbers" stopped meaning one thing. Keyed off
    the absence alone, the panel told the operator their own outline had been "pinned to the slide's
    consensus" — a provenance they can see is false, on the one row they know the history of."""
    verdict, why = tsr.fit_verdict({"rms_px": None, "inlier_frac": None, "radius_fixed": False},
                                   operator_edited=True)
    assert verdict != "fit good"
    assert "hand" in why.lower() and "consensus" not in why
    # the SAME empty fit, not edited, still reports the one reason it does know about
    assert "consensus" in tsr.fit_verdict({"rms_px": None, "inlier_frac": None})[1]


def test_the_diameter_is_shown_in_mm_when_a_scale_is_known_and_in_pixels_when_it_is_not():
    assert tsr.diameter_text(3280.0, 0.933) == "6.12 mm"
    assert tsr.diameter_text(3280.0, None) == "6,560 px"
    assert tsr.diameter_text(3280.0, 0.0) == "6,560 px", "a zero scale is no scale, not a 0 mm well"


def test_the_size_summary_attributes_its_numbers_only_to_the_circles_that_were_FITTED():
    """A mean diameter and a CV are measurements — the numbers an operator writes down and a methods
    section quotes. Averaging in an outline the operator dragged by hand reports a measurement of
    something nobody measured, and that circle's own row already reads "placed by hand"."""
    fitted = {"kind": "circle", "cx": 0.0, "cy": 0.0, "r": 100.0}
    byhand = {**fitted, "r": 500.0, "operator_edited": True}
    n_fit, n_hand, mean_r, cv = tsr.well_size_summary(
        {"A1": fitted, "A2": {**fitted, "r": 102.0}, "A3": byhand})
    assert (n_fit, n_hand) == (2, 1)
    assert mean_r == pytest.approx(101.0), "the hand-placed r=500 must not move the mean"
    assert cv == pytest.approx(0.990099, rel=1e-4), "and must not widen the spread either"
    # One fitted circle has no spread to report: zero is agreement between nothing.
    assert tsr.well_size_summary({"A1": fitted})[3] is None
    # Every circle placed by hand: the mean of what is on the image is still honest, the spread is not.
    n_fit, n_hand, mean_r, cv = tsr.well_size_summary({"A1": byhand, "A2": {**byhand, "r": 300.0}})
    assert (n_fit, n_hand) == (0, 2)
    assert mean_r == pytest.approx(400.0) and cv is None


def test_a_re_run_carries_each_named_well_onto_the_circle_that_stands_where_it_stood():
    """Find Wells is re-runnable by design (the shape and the expected count are controls on the
    panel), and its second press destroys every row. A well is identified by GEOMETRY — the new
    circle whose centre falls inside the outline that well was chosen on — and a well no new circle
    covers is reported, never quietly unset."""
    previous = [("A1", (0.0, 0.0, 100.0, 100.0)), ("A2", (200.0, 0.0, 100.0, 100.0))]
    found = [{"cx": 254.0, "cy": 48.0, "r": 50.0}, {"cx": 46.0, "cy": 52.0, "r": 50.0}]
    carried, dropped = tsr.carry_well_ids(found, previous)
    assert carried == {1: "A1", 0: "A2"}, "identified by where each circle is, not by row order"
    assert dropped == []
    # A detection that covers neither old outline: both wells are reported, and nothing is guessed.
    carried, dropped = tsr.carry_well_ids([{"cx": 9000.0, "cy": 9000.0, "r": 50.0}], previous)
    assert carried == {} and dropped == ["A1", "A2"]
    # Two new circles inside one old outline: the concentric one is that well, not the neighbour.
    carried, dropped = tsr.carry_well_ids(
        [{"cx": 95.0, "cy": 50.0, "r": 50.0}, {"cx": 50.0, "cy": 50.0, "r": 50.0}],
        [("A1", (0.0, 0.0, 100.0, 100.0))])
    assert carried == {1: "A1"} and dropped == []


# ---- the panel: what an operator can see and press -----------------------------------------------

def _panel(state=None, extent=(50000.0, 24933.0), experiment=None):
    """The REAL Slide Wells group built into a stand-in coverage column that ends in a stretch, the
    way the live one does. Mirrors test_targeting_window._slide_regions_panel; kept in step with it."""
    from qtpy.QtWidgets import QGroupBox, QVBoxLayout, QWidget
    from raman.core.app_state import AppState
    from raman.targeting import targeting_window as _tw

    f = _tw.TargetingWindow.__new__(_tw.TargetingWindow)
    f._state = AppState()                      # the REAL AppState: routed keys cannot be popped
    for k, v in (state or {}).items():
        f._state[k] = v
    # This is the SLIDE panel: since 2026-10-02 an image not answered as a slide gets the compact
    # one-well panel instead, so the fixture answers "a slide" unless the caller said otherwise.
    from raman.session import image_layout as _il
    if _il.answer_in(f._state) is None:
        _il.record_answer(f._state, _il.SLIDE)
    f._targeting_shared = {"get_experiment": (lambda: experiment)}
    f._logged = []
    f._log = lambda msg, color=None: f._logged.append(str(msg))
    f._mark_dirty = lambda: None
    f._bf_extent = lambda: extent
    f._plot = _FakePlot()

    host = QWidget()
    cov = QVBoxLayout(host)
    grp3 = QGroupBox("Fit Accuracy & Laser Spot")
    cov.addWidget(grp3)
    cov.addWidget(QGroupBox("Collection Coverage"))
    cov.addStretch(1)                          # the live column ends in one (_build_focal_z_banding)
    f._grp_fit_accuracy = grp3
    _tw.TargetingWindow._build_slide_regions_section(f, cov)
    return f, cov, host


class _FakePlot:
    """Stands in for the canvas: records what was added, so a test can assert the ROI's real state."""
    def __init__(self):
        self.items = []

    def addItem(self, it):
        self.items.append(it)

    def removeItem(self, it):
        if it in self.items:
            self.items.remove(it)


_WELLS = [{"cx": 4195.8, "cy": 3785.5, "r": 3298.8,
           "fit": {"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False}, "row": 0, "col": 0},
          {"cx": 11000.0, "cy": 3785.5, "r": 3298.8,
           "fit": {"rms_px": 41.2, "inlier_frac": 0.62, "radius_fixed": True}, "row": 0, "col": 1}]


def _as_well(rec):
    """A fixture record as the detector's own ``Well``, so a stubbed ``find_wells`` returns what the
    real one does and the panel's adapter (``well_to_state``) runs rather than being bypassed."""
    from raman.imaging.well_detection import Well
    fit = rec.get("fit") or {}
    return Well(cx=float(rec["cx"]), cy=float(rec["cy"]), r=float(rec["r"]),
                row=int(rec.get("row", 0)), col=int(rec.get("col", 0)),
                rms_px=float(fit.get("rms_px", 0.0)), inlier_frac=float(fit.get("inlier_frac", 0.0)),
                ang_coverage=float(fit.get("ang_coverage", 1.0)),
                texture_cue_frac=float(fit.get("texture_cue_frac", 0.0)),
                radius_fixed=bool(fit.get("radius_fixed", False)), score=1.0)


def _find_wells(app, monkeypatch, wells=None, expected=18, state=None, before=None):
    """Press Find Wells with the detector stubbed and the worker running inline.

    ``state`` is merged over the stand-in plane, for a test about what the slide already carries (a
    pixel size of its own, say) rather than about the detection. ``before(f)`` runs on the built panel
    just before the press, for what the operator does first (entering the well diameter, say).

    Only ``find_wells`` is stubbed: the overview is Task 5's real ``overview_from_array`` over a small
    stand-in plane, and the stub hands back real ``Well`` objects.

    ``dialogs.warn`` is stubbed onto ``f._warned`` for EVERY caller, not as a convenience: every
    refusal on this path opens a MODAL QMessageBox, which under ``offscreen`` blocks forever with no
    event loop to close it. Left live, a regression in the worker would hang the suite instead of
    failing it — which is exactly what happened while mutation-proving this task's step 19.
    """
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    f, cov, host = _panel({"bf_img": np.zeros((300, 600), np.float32), **(state or {})})
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: warned.append(msg))
    f._warned = warned
    monkeypatch.setattr(
        "raman.imaging.well_detection.find_wells",
        lambda image, **kw: [_as_well(w) for w in (wells if wells is not None else _WELLS)])
    monkeypatch.setattr(qt_worker, "_SYNC", True)      # the worker runs inline; no event loop needed
    f._slide_wells_expected.setValue(expected)
    f._slide_wells_shape_circles.setChecked(True)
    if before is not None:
        before(f)
    f._on_find_wells()
    return f, cov, host


def test_the_panel_offers_find_wells_a_shape_choice_and_an_expected_count(_app):
    f, _cov, _host = _panel()
    assert f._slide_wells_find_btn.text() == "Find Wells"
    assert f._slide_wells_shape_circles.text() == "Circles"
    assert f._slide_wells_shape_rects.text() == "Rectangles"
    assert f._slide_wells_shape_circles.isChecked(), "circular PDMS wells are the case this is for"
    assert f._slide_wells_expected.minimum() == 0, "0 must mean 'let the detector decide'"
    assert f._slide_wells_expected.maximum() == 24
    assert f._slide_wells_expected.value() == 18


def test_find_wells_with_no_slide_loaded_explains_itself(_app, monkeypatch):
    from raman.app import dialogs
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: said.append(msg))
    f, _cov, _host = _panel()                       # no bf_img
    f._on_find_wells()
    assert said and "bright field" in said[0].lower()


def test_find_wells_on_the_rectangles_setting_says_to_place_them_by_hand(_app, monkeypatch):
    """Beyond the plan's Step 15. The shape choice offers "Rectangles" and there is no rectangle
    detector: running the circle detector anyway would hand a coverslip slide a set of circles, which
    is the same class of silent wrongness as the two bugs below. Refused, naming the button instead.
    """
    import numpy as np
    from raman.app import dialogs
    from raman.imaging import well_detection
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: said.append(msg))
    # The detector must not run at all. Asserting only on the message would pass by coincidence: the
    # "no wells found" refusal also names “Place Boxes”, and a blank stand-in plane finds nothing.
    monkeypatch.setattr(well_detection, "find_wells",
                        lambda *_a, **_k: pytest.fail("the circle detector ran on a Rectangles slide"))
    f, _cov, _host = _panel({"bf_img": np.zeros((300, 600), np.float32)})
    f._slide_wells_shape_rects.setChecked(True)
    f._on_find_wells()
    assert said and "Rectangles" in said[0] and "choose Circles" in said[0], said
    assert f._slide_region_rows == [], "nothing may be placed from a shape nothing can detect"


def test_one_outline_on_the_image_is_passed_as_the_well_size_the_refusal_asked_for(_app, monkeypatch):
    """Both of the detector's refusals say "draw one circle on one well and press Find Wells again".
    This is the half that makes the second press do something different from the first.

    ``radius_px`` existed in ``well_detection`` and no caller ever passed it, so pressing Find Wells
    again after drawing a circle re-ran the identical radius sweep and refused identically — and on the
    3-well and single-well exports, where the sweep cannot see the true radius, the operator was left to
    eyeball an outline that carries no fit at all. A moulded slide's wells are one size, so ONE outline
    sizes the slide; two or more are not a size hint, because then the operator is re-running detection
    over circles a previous run placed.
    """
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.imaging import well_detection
    f, _cov, _host = _panel({"bf_img": np.zeros((300, 600), np.float32)})
    said, seen = [], []
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: said.append(msg))
    monkeypatch.setattr(qt_worker, "_SYNC", True)

    def _detect(image, **kw):
        seen.append(kw.get("radius_px"))
        return [_as_well(w) for w in _WELLS]

    monkeypatch.setattr(well_detection, "find_wells", _detect)
    f._slide_wells_shape_circles.setChecked(True)
    f._slide_wells_expected.setValue(2)
    f._on_find_wells()                       # the control: nothing on the image yet
    assert seen == [None], "with no outline to read, the detector must search for the radius itself"
    f._on_find_wells()                       # two circles from that run are on the image now
    assert seen[-1] is None, "several outlines are not one operator radius"
    f._clear_region_boxes()
    f._add_region_box(rect=(100.0, 50.0, 1234.0, 1234.0))
    f._on_find_wells()
    assert seen[-1] == pytest.approx(617.0), \
        "the one outline's radius in parent px must be handed to the detector as the slide's radius"
    assert any("617" in t or "1,234 px" in t for t in f._logged), \
        "and the operator must be told the size came from their outline, not from a measurement"
    assert not said, said


def test_a_refusal_the_detector_made_reaches_the_status_box(_app, monkeypatch):
    """An empty result is where the detector's own sentence matters MOST, and it was the one path that
    threw it away: ``_apply_found_wells`` returned early on an empty list with a fixed generic dialog,
    and the loop that shows ``notes`` sits after the placement code. So an operator whose slide holds
    two sizes of well was told "no wells were found" when six had been found and suppressed, and the
    next action the detector named was lost to the log.
    """
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.imaging import well_detection
    f, _cov, _host = _panel({"bf_img": np.zeros((300, 600), np.float32)})
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: said.append(msg))
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    refusal = ("6 well(s) were found at a radius of 1036 px, but a flat area 3.2x the size of one of "
               "them is left over, so some wells are probably a different size. Draw one circle on a "
               "well that was missed and press Find Wells again.")

    def _refuse(image, **kw):
        (kw.get("notes") if kw.get("notes") is not None else []).append(refusal)
        return []

    monkeypatch.setattr(well_detection, "find_wells", _refuse)
    f._slide_wells_shape_circles.setChecked(True)
    f._on_find_wells()
    assert any(refusal in t for t in f._logged), \
        "the refusal that actually happened must reach the status box, not only the session log"
    assert said and refusal in said[0], \
        "and the pop-up must say it too, instead of asserting that nothing was found"


def test_find_wells_strides_the_canvas_plane_through_task_5s_reader(_app, monkeypatch):
    """Detection runs on Task 5's ``overview_from_array`` over ``state["bf_img"]`` — the plane the
    canvas shows — hands ``find_wells`` that overview's own image and stride, and files each well
    through Task 5's ``well_to_state``.

    Not a re-read of ``bf_path``: when a slide-cut well is open, ``bf_img`` is a CROP of that file, so
    the circles would come back in the parent frame and be drawn displaced by the crop origin. Probed
    with DISTINCT values — a stride of 7 (the default target gives 1 or 18), and a detector id and a
    ``texture_cue_frac`` no default carries — so a wiring that passed a constant, re-derived the
    stride, or hand-built the record cannot pass by coincidence.
    """
    import dataclasses
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.imaging import well_detection
    plane = np.arange(700 * 2100, dtype=np.float32).reshape(700, 2100)
    seen = {}
    said = []
    # The worker's error path ends in a MODAL dialog, so a Find Wells that reads the wrong thing would
    # HANG this test rather than fail it. Captured, and asserted empty below.
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: said.append(msg))
    f, _cov, _host = _panel({"bf_path": "slide.tif", "bf_img": plane})
    real = well_detection.overview_from_array

    def _spy(p, **_kw):
        seen["plane"], seen["ov"] = p, real(p, target_px=300)     # 2100 / 300 -> stride 7
        return seen["ov"]

    def _never(*_a, **_k):
        raise AssertionError("Find Wells re-read the file instead of striding the canvas's plane")

    def _detect(image, **kw):
        seen["image"], seen["stride"] = image, kw.get("stride")
        return [dataclasses.replace(_as_well(w), detector="well_detection/probe",
                                    texture_cue_frac=0.37)
                for w in _WELLS]

    monkeypatch.setattr(well_detection, "overview_from_array", _spy)
    monkeypatch.setattr(well_detection, "read_overview", _never)
    monkeypatch.setattr(well_detection, "find_wells", _detect)
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    f._on_find_wells()
    assert not said, said[0]        # no refusal: the detection ran on what the canvas holds
    assert seen["plane"] is plane, "detection must stride the plane the canvas shows"
    assert seen["ov"].stride == 7, "the control: the spy really produced a non-default stride"
    assert seen["image"] is seen["ov"].image and seen["stride"] == 7, \
        "find_wells must get the overview's own image and the stride it was made at"
    rec = f._slide_region_rows[0][2]._well_circle
    assert rec["detector"] == "well_detection/probe", "the id must come from the Well, not a constant"
    assert rec["fit"]["texture_cue_frac"] == 0.37 and rec["fit"]["ang_coverage"] == 1.0, \
        "the whole fit must ride along, as well_to_state writes it"
    assert rec["overview_stride"] == 7


def test_find_wells_puts_one_circle_per_well_on_the_image(_app, monkeypatch):
    f, _cov, _host = _find_wells(_app, monkeypatch)
    assert len(f._slide_region_rows) == 2
    for (roi, _combo, row), well in zip(f._slide_region_rows, _WELLS):
        assert tuple(float(v) for v in roi.size()) == (2 * well["r"], 2 * well["r"])
        assert float(roi.pos()[0]) == pytest.approx(well["cx"] - well["r"])
        assert row._well_circle["r"] == pytest.approx(well["r"])


def test_a_row_shows_its_measured_diameter_and_whether_to_check_the_fit(_app, monkeypatch):
    f, _cov, _host = _find_wells(_app, monkeypatch)
    texts = [row._region_label.text() for _r, _c, row in f._slide_region_rows]
    assert "6,598 px" in texts[0] and "wall measured" in texts[0]
    assert "CHECK THIS FIT" in texts[1], "a borrowed radius must be visible, not buried in a tooltip"


def test_a_frame_clipped_circle_can_still_be_dragged_into_place(_app, monkeypatch):
    """maxBounds clamps translate(). With QRectF(0,0,W,H) a clipped well stops dead at the edge."""
    clipped = [{"cx": 600.0, "cy": 3785.5, "r": 3298.8,
                "fit": {"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False},
                "row": 0, "col": 0}]
    f, _cov, _host = _find_wells(_app, monkeypatch, wells=clipped, expected=1)
    roi = f._slide_region_rows[0][0]
    roi.translate([-500.0, 0.0])
    assert float(roi.pos()[0]) == pytest.approx(600.0 - 3298.8 - 500.0), \
        "the drag was clamped: a well hanging off the frame cannot be nudged onto its wall"


def test_resizing_a_circle_updates_its_rows_diameter_and_withdraws_the_fit_good_verdict(
        _app, monkeypatch):
    """The row's label quotes a MEASUREMENT — the number an operator writes down for a well.

    The sync never refreshed the row, so after resizing a well the label still read "6,598 px  fit
    good" with the detector's RMS in its tooltip while the state held the new radius and no fit numbers
    at all: the displayed diameter and the displayed quality were both the opposite of the truth.
    Step 17's own comment says the outline on the image is the truth; the label has to follow it.
    """
    f, _cov, _host = _find_wells(_app, monkeypatch)
    roi, _combo, row = f._slide_region_rows[0]
    assert "6,598 px" in row._region_label.text() and "wall measured" in row._region_label.text()
    roi.setSize([7000.0, 7000.0])                     # the operator drags the circle's edge outwards
    f._sync_slide_regions_from_boxes()
    text, tip = row._region_label.text(), row._region_label.toolTip()
    assert "7,000 px" in text, "the label must report the outline on the image, not the detector's fit"
    assert "wall measured" not in text, "a hand-sized circle has no measured wall to report"
    assert "16.8" not in tip, "and must stop quoting the wall RMS of a circle nobody fitted"
    assert row._well_circle["r"] == pytest.approx(3500.0)


def test_a_hand_placed_circle_keeps_saying_so_through_a_save_and_a_reload(_app, monkeypatch):
    """``operator_edited`` is provenance, and provenance that evaporates is worse than none.

    Two ways it used to evaporate: ``moved`` is computed against the record the row already holds — the
    EDITED one after the first sync and after a reload — so the next sync rewrote the flag back to
    False; and ``normalize_well_shapes``, which every reader of a stored shape map cleans through, did
    not carry the key at all, so no downstream reader or experiment index ever saw it.
    """
    from raman.session.capture_split import normalize_well_shapes
    f, _cov, _host = _find_wells(_app, monkeypatch)
    roi, combo, row = f._slide_region_rows[0]
    combo.setCurrentIndex(combo.findData("A1"))
    roi.setSize([7000.0, 7000.0])
    f._sync_slide_regions_from_boxes()
    rec = (f._state.get("slide_region_wells") or {})["A1"]
    assert rec["operator_edited"] is True
    tip = row._region_label.toolTip()
    assert "hand" in tip.lower() and "consensus" not in tip, tip
    stored = normalize_well_shapes({"A1": rec})
    assert stored["A1"].get("operator_edited") is True, \
        "the flag must survive the one normalizer every reader of a stored shape map goes through"
    # Now come back the way a session load does: from the stored record and its clipped crop box.
    f._state["slide_region_wells"] = stored
    f._state["slide_regions"] = {"A1": (rec["cx"] - rec["r"], rec["cy"] - rec["r"],
                                        2 * rec["r"], 2 * rec["r"])}
    f._restore_region_boxes()
    f._sync_slide_regions_from_boxes()
    assert (f._state.get("slide_region_wells") or {})["A1"]["operator_edited"] is True, \
        "the first sync after a reload re-attributed a hand-placed circle to the detector"


# ---- pressing Find Wells a second time ------------------------------------------------------------

def _find_wells_again(f, monkeypatch, wells):
    """Press Find Wells a second time, with the detector reporting ``wells`` on this run."""
    from raman.imaging import well_detection
    monkeypatch.setattr(well_detection, "find_wells",
                        lambda image, **kw: [_as_well(w) for w in wells])
    f._on_find_wells()


def test_a_second_find_wells_keeps_the_wells_the_operator_had_already_chosen(_app, monkeypatch):
    """This was the one destructive path on this panel that said nothing at all.

    ``_apply_found_wells`` cleared every row, and the sync then wrote ``slide_regions = {}`` and
    ``slide_region_wells = {}`` into the session and marked it dirty — no dialog, no message naming
    what went, and the only log line was "Found 2 well(s)…". Answer the unsaved-changes prompt by
    saving (or swap wells, which saves) and the empty split is what reaches the session file. Find
    Wells is re-runnable BY DESIGN — the shape and the expected count are controls on this panel — so
    a second press keeps every well it can still identify.

    The operator's wells are B3 and C4, not the A1 and A2 Find Wells gives these two circles by
    position: a name Find Wells gave is named again on the next press (it follows the view), so only a
    DIFFERENT name is the operator's choice and exercises the carrying at all.
    """
    f, _cov, _host = _find_wells(_app, monkeypatch)
    for (_roi, combo, _row), wid in zip(f._slide_region_rows, ("B3", "C4")):
        combo.setCurrentIndex(combo.findData(wid))
    assert sorted(f._state.get("slide_regions") or {}) == ["B3", "C4"], "the control: both named"
    f._logged.clear()
    # The same two wells, found a few pixels over — which is what a re-run on one slide really does.
    _find_wells_again(f, monkeypatch, [{**w, "cx": w["cx"] + 40.0} for w in _WELLS])
    assert [c.currentData() for _r, c, _w in f._slide_region_rows] == ["B3", "C4"], \
        "the second press threw away the operator's well assignments"
    assert sorted(f._state.get("slide_regions") or {}) == ["B3", "C4"], \
        "and wrote the empty split into the session"
    wells = f._state.get("slide_region_wells") or {}
    assert wells["B3"]["cx"] == pytest.approx(_WELLS[0]["cx"] + 40.0), \
        "each well must now hold the NEW circle — the re-run is what the operator asked for"
    assert any("B3" in m and "C4" in m for m in f._logged), \
        "replacing named outlines has to be said out loud: " + " | ".join(f._logged)


def test_a_second_find_wells_names_the_wells_it_could_not_carry_forward(_app, monkeypatch):
    """Carrying a well onto a new circle is a geometric claim, and where it cannot be made the well
    IS unset. That is the operator's work, so it is reported by name rather than left to be noticed as
    an empty combo. The operator's wells differ from the position names, for the reason given above."""
    f, _cov, _host = _find_wells(_app, monkeypatch)
    for (_roi, combo, _row), wid in zip(f._slide_region_rows, ("B3", "C4")):
        combo.setCurrentIndex(combo.findData(wid))
    f._logged.clear()
    elsewhere = [{"cx": 40000.0, "cy": 20000.0, "r": 3298.8,
                  "fit": {"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False},
                  "row": 0, "col": 0}]
    _find_wells_again(f, monkeypatch, elsewhere)
    assert len(f._slide_region_rows) == 1
    # The new circle stands where no named well stood, so nothing is CARRIED onto it — it is given the
    # well at its own grid position instead, as every circle Find Wells places now is (notebook
    # 2026-09-21, "Segment Cells stays inside the wells Find Wells found"). What the operator had
    # chosen is still gone, and still has to be said.
    assert sorted(f._state.get("slide_regions") or {}) == ["A1"], \
        "the new circle is named by its position (row 0, column 0), not by what stood elsewhere"
    said = [m for m in f._logged if "B3" in m and "C4" in m]
    assert said, "the wells that were dropped were not named: " + " | ".join(f._logged)
    assert "choose" in said[0].lower(), "a message about lost work has to say what to do next"


# ---- a well swap while Find Wells is in flight ----------------------------------------------------
#
# The two layers this branch already requires of a background run that writes savable state (plan
# Task 10, step 6): the swap CANCELS the run, and the handler STAMPS what it computed with the well it
# computed it for. Cancelling is the predictable behaviour; the stamp is the guarantee, because it holds
# for any route that re-points the active well without knowing to cancel this group. Find Wells raises
# no modal indicator at all — it only disables its own button — so an interactive click on another well
# mid-detection is reachable here, more reachable than in the debris run the standard was set for.


def test_a_swap_cancels_find_wells_and_gives_its_button_back(_app, monkeypatch):
    """Layer 1, on the real asynchronous path.

    A bare ``qt_worker.cancel_group`` is not enough: a cancelled task delivers no terminal callback,
    and ``_apply_found_wells`` / ``_find_wells_failed`` are the only two places Find Wells is
    re-enabled — so a bare cancel would leave the button dead for the rest of the session. That is the
    ``ExploreWindow.cancel_build`` stranding, in a second place.
    """
    import threading
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.core.qt_wait import in_flight_task_names, wait_for
    from raman.imaging import well_detection
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: said.append(msg))
    f, _cov, _host = _panel({"bf_img": np.zeros((300, 600), np.float32)})
    started, release = threading.Event(), threading.Event()

    def _blocking(image, **_kw):
        started.set()
        release.wait(10.0)                          # still running when the operator swaps wells
        return [_as_well(w) for w in _WELLS]

    monkeypatch.setattr(well_detection, "find_wells", _blocking)
    # A genuine worker thread and a genuine queued main-thread callback: the whole suite runs with
    # RAMAN_SYNC_COMPUTE=1, under which run_task is inline and there is no "in flight" to cancel.
    prev = qt_worker.set_synchronous(False)
    try:
        f._on_find_wells()
        assert wait_for(started.is_set, 10.0), "premise: the detector never started"
        assert not f._slide_wells_find_btn.isEnabled(), "premise: the run disables its own button"
        f.cancel_find_wells()                       # what WellSwapDriver.quiesce_workers calls
        assert f._slide_wells_find_btn.isEnabled(), \
            "a cancelled run delivers no callback, so the cancel itself must give the button back"
    finally:
        release.set()
        assert wait_for(lambda: "find_wells" not in in_flight_task_names(), 10.0), \
            "the cancelled detection never delivered"
        qt_worker.set_synchronous(prev)
    assert f._slide_region_rows == [], "a cancelled detection must place nothing"
    assert not (f._state.get("slide_regions") or {}), "and must write nothing to the session"
    assert not said, said


def test_cancelling_find_wells_when_nothing_is_running_touches_nothing(_app):
    """The control for the one above: the re-enable is gated on the cancel having really stopped
    something, per ``qt_worker.cancel_group``'s own rule. A swap with no detection in flight must not
    reach into this panel and say a run was stopped."""
    f, _cov, _host = _panel()
    f._slide_wells_find_btn.setEnabled(False)       # some other reason, not a Find Wells run
    f.cancel_find_wells()
    assert not f._slide_wells_find_btn.isEnabled()
    assert f._logged == [], f._logged


def test_wells_found_for_another_well_are_discarded_instead_of_drawn_onto_it(_app, monkeypatch):
    """Layer 2. The failure this refuses, measured on the shape of the real workflow: press Find Wells
    on the parent slide, then click well A1 on the plate while the detection runs. ``_apply_found_wells``
    cleared A1's restored outline, drew the parent slide's circles on A1's cropped frame, and the sync
    overwrote A1's own ``slide_regions`` and marked the session dirty."""
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.imaging import well_detection
    monkeypatch.setattr(dialogs, "warn",
                        lambda _p, msg: pytest.fail(f"a stale result must not open a dialog: {msg}"))
    f, _cov, _host = _panel({"bf_img": np.zeros((300, 600), np.float32),
                             "active_well_id": "A1",
                             "slide_regions": {"A1": (0.0, 0.0, 100.0, 100.0)}})
    f._restore_region_boxes()
    marks = []
    f._mark_dirty = lambda: marks.append(1)

    def _swap_mid_detection(image, **_kw):
        f._state["active_well_id"] = "A3"           # the operator clicked another well on the plate
        return [_as_well(w) for w in _WELLS]

    monkeypatch.setattr(well_detection, "find_wells", _swap_mid_detection)
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    f._on_find_wells()
    assert len(f._slide_region_rows) == 1, "the open well's own outline must still be the only one"
    assert (f._state.get("slide_regions") or {}) == {"A1": (0.0, 0.0, 100.0, 100.0)}, \
        "the open well's region was overwritten by a detection made for another well"
    assert not marks, "nothing was applied, so nothing may mark the session dirty"
    assert any("A1" in m and "A3" in m for m in f._logged), f._logged
    assert f._slide_wells_find_btn.isEnabled(), "the run ended, so the button comes back either way"


def test_wells_found_on_a_bright_field_that_has_since_been_replaced_are_discarded(_app, monkeypatch):
    """The same layer for the other half of the identity: the PLANE the circles were measured on.

    A session load or another Load Bright Field puts a different image under the canvas, and circles
    measured on the old one are wrong by the new frame's origin. Compared with ``is not``, never
    ``!=``: comparing two arrays gives an array, and a frame replaced by one of the same shape and
    values would compare equal anyway. No ``active_well_id`` here, so the well check is inert and this
    can only pass on the plane check.
    """
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.imaging import well_detection
    monkeypatch.setattr(dialogs, "warn",
                        lambda _p, msg: pytest.fail(f"a stale result must not open a dialog: {msg}"))
    f, _cov, _host = _panel({"bf_img": np.zeros((300, 600), np.float32)})
    marks = []
    f._mark_dirty = lambda: marks.append(1)

    def _reload_mid_detection(image, **_kw):
        f._state["bf_img"] = np.zeros((300, 600), np.float32)      # same shape, different array
        return [_as_well(w) for w in _WELLS]

    monkeypatch.setattr(well_detection, "find_wells", _reload_mid_detection)
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    f._on_find_wells()
    assert f._slide_region_rows == [], "circles measured on a replaced bright field must not be placed"
    assert not marks
    assert any("bright field" in m for m in f._logged), f._logged


def test_a_grid_bigger_than_the_plate_is_refused_at_find_wells(_app, monkeypatch):
    wide = [{"cx": 1000.0 * (c + 1), "cy": 1000.0 * (r + 1), "r": 300.0,
             "fit": {"rms_px": 1.0, "inlier_frac": 1.0, "radius_fixed": False}, "row": r, "col": c}
            for r in range(5) for c in range(2)]
    f, _cov, _host = _find_wells(_app, monkeypatch, wells=wide, expected=0)
    said = f._warned                        # _find_wells owns the warn stub (see its docstring)
    assert said and "A1 to D6" in said[0]
    assert f._slide_region_rows == [], "nothing may be placed from a grid that cannot be named"


# ---- the two ways a well used to disappear without a word ----------------------------------------

class _Exp:
    """An experiment where A2 is already acquired — the state that dropped A2 from the combo.

    It has a FOLDER: only an experiment folder has acquired wells to protect. With none open the bus hands
    back the derived plate of the loaded session, and it no longer blocks any well name (2026-10-02)."""
    folder = "/experiments/Plate A.rexp"

    def __init__(self, acquired=("A2",)):
        self._acq = set(acquired)

    def well_status_of(self, wid):
        return "acquired" if wid in self._acq else "planned"


def test_an_acquired_wells_row_keeps_its_own_well_in_the_combo(_app):
    """The bug: an acquired well is dropped from the combo, so restoring its row left the combo on
    "Choose a well" — and the very next sync deleted that well's region from state. The well the row
    ALREADY holds is always offered; every other acquired well still is not."""
    f, _cov, _host = _panel({"slide_regions": {"A2": (0, 0, 100, 100)}}, experiment=_Exp())
    # A row that names nothing, built FIRST. Without it the comprehension below scans an empty list and
    # the second half of the fix — that include= widens one row's combo and no other's — is not tested
    # at all, which is the half that keeps assign_regions' refusal of an acquired well meaningful.
    f._add_region_box(rect=(200.0, 0.0, 100.0, 100.0))
    roi = f._add_region_box(rect=(0.0, 0.0, 100.0, 100.0), well_id="A2")
    combo = f._slide_region_rows[-1][1]
    assert combo.currentData() == "A2", "the row must come back on the well it was saved with"
    assert combo.findData("A4") >= 0, "a well that is NOT acquired is still offered"
    assert f._slide_region_rows[:-1], "the fixture must have a row to scan, or the claim below is empty"
    assert "A2" not in [c[1].itemText(i) for c in f._slide_region_rows[:-1]
                        for i in range(c[1].count())], "other rows must not be offered A2"
    assert roi is not None


def test_restoring_an_acquired_well_does_not_delete_its_region(_app):
    f, _cov, _host = _panel({"slide_regions": {"A2": (0, 0, 100, 100)}}, experiment=_Exp())
    f._restore_region_boxes()
    f._sync_slide_regions_from_boxes()
    assert sorted(f._state.get("slide_regions") or {}) == ["A2"], \
        "the sync after a restore deleted the acquired well's region"


def test_a_well_chosen_twice_is_refused_out_loud_and_save_is_blocked(_app):
    f, _cov, _host = _panel({"bf_path": "slide.tif"})
    for _ in range(2):
        f._add_region_box(rect=(0.0, 0.0, 100.0, 100.0))
    for _roi, combo, _row in f._slide_region_rows:
        combo.setCurrentIndex(combo.findData("A2"))
    f._sync_slide_regions_from_boxes()
    assert (f._state.get("slide_regions") or {}) == {}, \
        "a well named twice must not commit either box"
    assert not f._slide_regions_save_btn.isEnabled()
    assert "A2" in f._slide_regions_summary_lbl.text()
    assert "twice" in f._slide_regions_summary_lbl.text().lower()


def test_save_is_still_blocked_while_one_well_is_named_twice_and_the_others_are_not(_app):
    """Beyond the plan's step 23. Here ``regions`` is NOT empty, so gating Save on ``bool(regions)``
    alone would re-enable it while two outlines stand refused — and Save Slide Wells would commit a
    split with that well missing and no sign of why."""
    f, _cov, _host = _panel({"bf_path": "slide.tif"})
    for _ in range(3):
        f._add_region_box(rect=(0.0, 0.0, 100.0, 100.0))
    for (_roi, combo, _row), wid in zip(f._slide_region_rows, ("A1", "A2", "A2")):
        combo.setCurrentIndex(combo.findData(wid))
    f._sync_slide_regions_from_boxes()
    assert sorted(f._state.get("slide_regions") or {}) == ["A1"]
    assert not f._slide_regions_save_btn.isEnabled(), \
        "Save must stay blocked while A2 is claimed by two outlines"


def test_a_circle_restores_from_its_radius_and_not_from_its_clipped_box(_app):
    """CircleROI.setSize accepts a NON-SQUARE size, and the crop box is clipped to the frame: five of
    the eighteen real wells have a box narrower than their own diameter. Restoring from the box would
    shrink those five wells and silently drop the cells outside the shrunken circle."""
    f, _cov, _host = _panel({
        "slide_regions": {"A1": (0, 486, 3495, 6598)},          # clipped at x = 0
        "slide_region_wells": {"A1": {"kind": "circle", "cx": 195.8, "cy": 3785.5, "r": 3298.8,
                                      "fit": {"rms_px": 16.8, "inlier_frac": 0.99,
                                              "radius_fixed": False},
                                      "detector": "well_detection/1"}}})
    f._restore_region_boxes()
    roi = f._slide_region_rows[0][0]
    w, h = (float(v) for v in roi.size())
    assert w == h == pytest.approx(2 * 3298.8), "the circle must come back from r, not from the box"
    assert float(roi.pos()[0]) == pytest.approx(195.8 - 3298.8), "and keep its measured centre"


def test_the_summary_does_not_nag_about_a_one_pixel_difference_between_fitted_circles(_app):
    """region_size_notice, handed only the boxes, fires on a 1 px difference. Eighteen independently
    fitted circles differ by construction (the measured diameter CV of the real slide is in
    ``well_detection``'s module docstring, which is where that number is kept), so that notice would be
    permanently on and permanently useless."""
    wells = {f"A{c}": {"kind": "circle", "cx": 4000.0 * c, "cy": 3785.5, "r": 3298.8 + c,
                       "fit": {"rms_px": 16.0, "inlier_frac": 0.99, "radius_fixed": False},
                       "detector": "well_detection/1"} for c in (1, 2, 3)}
    regions = {w: (0.0, 0.0, 6598.0 + i, 6598.0) for i, w in enumerate(wells)}
    f, _cov, _host = _panel({"slide_regions": regions, "slide_region_wells": wells})
    f._refresh_slide_regions_summary()
    text = f._slide_regions_summary_lbl.text()
    assert "different sizes" not in text
    assert "6.60 mm" not in text                      # no scale in this state: pixels, not mm
    assert "CV" in text, "the honest summary of fitted circles is their spread, not a warning"


def _sized_wells(radii, edited=()):
    """A ``slide_region_wells`` map of circles with the given radii, and the crop each sits in.

    ``edited`` names the wells whose circle the operator dragged — the case whose fit numbers are
    cleared, and whose row therefore reads "placed by hand".
    """
    wells, regions = {}, {}
    for i, r in enumerate(radii, start=1):
        wid = f"A{i}"
        fit = ({"rms_px": None, "inlier_frac": None, "radius_fixed": False} if wid in edited
               else {"rms_px": 16.0, "inlier_frac": 0.99, "radius_fixed": False})
        rec = {"kind": "circle", "cx": 10000.0 * i, "cy": 9000.0, "r": float(r), "fit": fit,
               "detector": "well_detection/1", "operator_edited": wid in edited}
        wells[wid] = rec
        regions[wid] = (rec["cx"] - r, rec["cy"] - r, 2.0 * r, 2.0 * r)
    return {"slide_regions": regions, "slide_region_wells": wells}


def test_the_summary_measures_the_fitted_circles_and_counts_the_hand_placed_ones_apart(_app):
    """A real slide read "Well 2  9,000 px  placed by hand" in its row and "2 well(s) found — 7,799 px
    across (CV 15.40%)" in its summary: that CV was the distance between a fit and a drag, presented
    as the spread of a measurement. The mean and the CV are the numbers an operator writes down and a
    methods section quotes, so they are computed over the FITTED circles only."""
    f, _cov, _host = _panel(_sized_wells([3298.8, 3300.0, 4500.0], edited=("A3",)))
    f._refresh_slide_regions_summary()
    text = f._slide_regions_summary_lbl.text()
    assert "2 well(s) measured" in text, text
    assert "1 placed by hand" in text, text
    assert "well(s) found" not in text, "a hand-drawn outline was not found by anything: " + text
    assert "CV 0.02%" in text, \
        "the spread must be the two fits' (15.30% with the dragged circle averaged in): " + text
    assert "6,599 px" in text, "and the mean diameter must be theirs too: " + text


def test_a_slide_of_hand_placed_circles_reports_no_spread_at_all(_app):
    """With nothing fitted there is no measurement to average: a CV over outlines the operator drew is
    a number about their dragging, not about the slide. The mean of what is on the image is still the
    honest answer to "how big are these", so it stays — under a heading that says who drew them."""
    f, _cov, _host = _panel(_sized_wells([3000.0, 3400.0], edited=("A1", "A2")))
    f._refresh_slide_regions_summary()
    text = f._slide_regions_summary_lbl.text()
    assert "CV" not in text, text
    assert "2 well(s) placed by hand" in text, text
    assert "6,400 px" in text, "the mean of the two hand-drawn diameters: " + text


# ---- the crop a circle is cut by, and refusals that must not outlive their rows ------------------

_CLIPPED = [{"cx": 600.0, "cy": 3785.5, "r": 3298.8,          # hangs 2,699 px off the left edge
             "fit": {"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False},
             "row": 0, "col": 0}]


def test_a_frame_clipped_wells_stored_crop_is_clipped_to_the_frame(_app, monkeypatch):
    """``state["slide_regions"]`` is the CROP, and every consumer cuts the image by it:
    ``well_source.apply_roi`` REFUSES a window running off the image rather than clipping it. Five of
    the eighteen real wells hang over the frame, so storing the circle's raw bounding box for them made
    Save Slide Wells and the per-well segmentation both die on "roi (x=-2698, ...) falls outside the
    24933x50000 image", and left ``capture_split._box_holds_circle`` unable ever to raise the
    part-of-the-well caveat that a clipped crop is exactly the case for. Only the crop is clipped: the
    circle is the measurement and keeps its centre and radius.
    """
    f, _cov, _host = _find_wells(_app, monkeypatch, wells=_CLIPPED, expected=1)
    combo = f._slide_region_rows[0][1]
    combo.setCurrentIndex(combo.findData("A1"))
    region = (f._state.get("slide_regions") or {})["A1"]
    x, y, w, h = (float(v) for v in region)
    assert (x, y) == (0.0, 486.0), "the crop must start inside the frame, not at x = -2,698.8"
    assert x + w <= 50000.0 and y + h <= 24933.0, "and must end inside it"
    assert all(float(v).is_integer() for v in region), "a crop is a whole pixel window, not a fraction"
    rec = (f._state.get("slide_region_wells") or {})["A1"]
    assert rec["cx"] == pytest.approx(600.0) and rec["r"] == pytest.approx(3298.8), \
        "the circle keeps the geometry that was measured; only its crop is clipped"
    assert float(f._slide_region_rows[0][0].pos()[0]) == pytest.approx(600.0 - 3298.8), \
        "and the outline on the image is not pulled back onto the frame either"


def test_a_circle_dragged_entirely_off_the_frame_is_refused_by_name(_app, monkeypatch):
    """No crop can be cut for it at all, so committing anything for that well would be committing a
    window no reader can open. Refused out loud, with the well's name: the circle is still on screen a
    diameter off the frame, which is where the operator has to go to fix it."""
    f, _cov, _host = _find_wells(_app, monkeypatch, wells=_CLIPPED, expected=1)
    roi, combo, _row = f._slide_region_rows[0]
    combo.setCurrentIndex(combo.findData("A1"))
    roi.setPos([-6700.0, 486.7])                       # the whole disc is now left of the image
    f._sync_slide_regions_from_boxes()
    assert (f._state.get("slide_regions") or {}) == {}, \
        "a circle with no crop must not commit a window that falls outside the image"
    text = f._slide_regions_summary_lbl.text()
    assert "A1" in text and "off the bright field" in text, text
    assert "drag" in text.lower(), "a refusal has to say what to do next"
    # And, like the duplicate refusal, it is a claim about a ROW: it must not outlive the rows. A
    # restore and a bright-field load both destroy them without re-syncing.
    f._state["slide_regions"] = {"A1": (0.0, 0.0, 100.0, 100.0)}
    f._restore_region_boxes()
    f._refresh_slide_regions_summary()
    assert "off the bright field" not in f._slide_regions_summary_lbl.text(), \
        "the refusal outlived the row it was about"


def test_a_well_the_detector_dropped_is_reported_to_the_operator(_app, monkeypatch):
    """With 18 expected and 19 accepted, ``find_wells`` drops the weakest and the count then AGREES
    with what the operator typed — so the panel's own mismatch note is skipped, and the ONE case where
    a well was thrown away was the one case that read as clean. Over-detection on smooth PDMS is a
    measured failure mode on this slide, so the drop has to reach the operator, and the control's
    tooltip must not claim the count is never acted on."""
    import numpy as np
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.imaging import well_detection
    f, _cov, _host = _panel({"bf_img": np.zeros((300, 600), np.float32)})
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: None)
    seen = {}

    def _detect(image, *, stride, expected=None, notes=None, **_kw):
        seen["expected"] = expected
        if notes is not None:                          # what the real detector does when it trims
            notes.append("19 wells were found but 18 were expected, so the weakest was dropped.")
        return [_as_well(w) for w in _WELLS]

    monkeypatch.setattr(well_detection, "find_wells", _detect)
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    f._slide_wells_expected.setValue(18)
    f._slide_wells_shape_circles.setChecked(True)
    f._on_find_wells()
    assert seen["expected"] == 18, "the control: the hint really was passed to the detector"
    assert any("dropped" in m for m in f._logged), \
        "the detector's report of the drop never reached the operator: " + " | ".join(f._logged)
    tip = f._slide_wells_expected.toolTip()
    assert "not an input" not in tip, "the count IS an input: extras are dropped to match it"
    assert "dropped" in tip.lower(), "so the tooltip has to say what a count you give does"


def test_a_restore_after_a_duplicate_leaves_no_duplicate_refusal_behind(_app):
    """``_slide_wells_duplicates`` described ROWS, and the rows are destroyed by every restore and
    every bright-field load while the flag stayed set. The summary then went on telling the operator
    that A2 is chosen twice and to change one of the rows, in a session whose only region is A1 and
    with no row holding A2 — and Save Slide Wells stayed disabled with nothing on screen to fix."""
    f, _cov, _host = _panel({"bf_path": "slide.tif"})
    for _ in range(2):
        f._add_region_box(rect=(0.0, 0.0, 100.0, 100.0))
    for _roi, combo, _row in f._slide_region_rows:
        combo.setCurrentIndex(combo.findData("A2"))
    f._sync_slide_regions_from_boxes()
    assert f._slide_wells_duplicates == ["A2"], "the control: the duplicate really was recorded"
    # Exactly what targeting_session._restore_slide_regions does — and deliberately no re-sync, so
    # that a restore cannot mark the session dirty.
    f._state["slide_regions"] = {"A1": (0.0, 0.0, 100.0, 100.0)}
    f._restore_region_boxes()
    f._refresh_slide_regions_summary()
    text = f._slide_regions_summary_lbl.text()
    assert "twice" not in text.lower() and "A2" not in text, text
    assert f._slide_regions_save_btn.isEnabled(), \
        "Save stayed blocked by a duplicate that no row on screen holds any more"


# ---- where the panel lands, and how its labels read ----------------------------------------------

def test_the_slide_wells_group_is_anchored_and_not_stranded_after_the_stretch(_app):
    """The panel repeated this bug once already: a bare addWidget() lands BEHIND the coverage
    column's trailing stretch and renders below Optimal Sensor Placement, where nobody finds it."""
    _f, cov, _host = _panel()
    titles = []
    for i in range(cov.count()):
        w = cov.itemAt(i).widget()
        titles.append(None if w is None else getattr(w, "title", lambda: type(w).__name__)())
    assert "Slide Wells" in titles
    stretches = [i for i in range(cov.count()) if cov.itemAt(i).spacerItem() is not None]
    assert stretches, "the fixture must model the live column's trailing stretch"
    assert titles.index("Slide Wells") < min(stretches)
    assert titles.index("Slide Wells") == titles.index("Fit Accuracy & Laser Spot") + 1


def test_the_disabled_per_region_checkbox_names_the_panel_it_is_actually_in(_app):
    """This task renamed the panel to "Slide Wells", and this message — in the renamed panel's own
    file — went on sending the operator to a group called "Slide Regions", which is not a title on
    screen any more. Asserted on the RENDERED tooltip, which is the thing an operator reads."""
    from qtpy.QtWidgets import QCheckBox
    f, _cov, _host = _panel()
    f._chk_seg_by_region = QCheckBox("")
    f._sync_seg_by_region_enabled()                    # no regions drawn: the disabled-state tooltip
    tip = f._chk_seg_by_region.toolTip()
    assert "Slide Wells" in tip and "Slide Regions" not in tip, tip


def test_no_live_message_anywhere_sends_the_operator_to_a_panel_called_slide_regions():
    """The panel is titled "Slide Wells", and three messages in OTHER modules went on naming "Slide
    Regions" — a title that is not on screen anywhere. One of them also named a button that does not
    exist ("Add a coverslip box"), so it pointed at two things the operator cannot find.

    A static scan rather than three widget tests: the failure mode is a string that outlived a rename,
    and it is the whole repository's strings that have to be checked, not the three that were found.
    Docstrings are exempt — history and design notes may name what the panel used to be called — and
    so are comments, which ast does not carry.
    """
    import ast
    import pathlib
    root = pathlib.Path(tsr.__file__).resolve().parents[1]      # src/raman
    offenders = []
    for path in sorted(root.rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = set()                         # the docstring NODES, by identity: ``tree`` holds them
        for node in ast.walk(tree):
            body = getattr(node, "body", None) if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) else None
            first = (body or [None])[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                docs.add(id(first.value))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if "Slide Regions" in node.value and id(node) not in docs:
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == [], \
        "these live strings name a panel that is not on screen: " + ", ".join(offenders)


def test_every_new_label_on_this_panel_follows_the_house_style(_app):
    """Buttons and group titles are Title Case; the form's own labels are spelled out with a capital
    first letter.

    Read off the BUILT panel, never from literals written here. Seven of this test's nine assertions
    used to be made against its own strings — ``for text in ("Slide Wells", …): assert
    _is_title_case(text)`` — so renaming the group to "slide wells" or the field to "expected wells"
    left it green: it could not fail on the thing it claimed to test.
    """
    from qtpy.QtWidgets import QFormLayout
    from test_ui_titlecase import _is_title_case
    f, _cov, _host = _panel()
    rendered = [f._grp_slide_regions.title(), f._slide_wells_find_btn.text(),
                f._slide_regions_btn.text(), f._slide_regions_add_btn.text(),
                f._slide_regions_save_btn.text()]
    assert rendered == ["Slide Wells", "Find Wells", "Place Boxes", "Add One More Well",
                        "Save Slide Wells"], rendered
    for text in rendered:
        assert _is_title_case(text), text
    form = f._slide_wells_expected.parentWidget().findChildren(QFormLayout)[0]
    labels = [form.itemAt(i, QFormLayout.ItemRole.LabelRole).widget().text()
              for i in range(form.rowCount())]
    assert labels == ["Shape", "Expected wells", "Well diameter in millimetres"], labels
    for label in labels:
        assert label[0].isupper() and label == label.strip(), label
    assert f._slide_wells_find_btn.toolTip(), "every new control says what it does"
    assert f._slide_wells_expected.toolTip()
    assert f._slide_wells_diameter_mm.toolTip()


# ---- the wells are a RULER: the slide's pixel size, from its own geometry -------------------------

_WELL_D_PX = 2.0 * 3298.8          # the fixture's two fitted circles, both r = 3298.8
_WELL_UPP = 6000.0 / _WELL_D_PX    # 6.00 mm moulded over that measured diameter: ~0.9094 µm/px


_OBJ_10X = 0.754884               # keyence_um_per_px(10): what an operator's 10x pick puts in force


def _scale_readouts(f):
    """Give the stand-in panel the window's REAL scale readouts — the imaging-objective picker, the
    green scale label and the hidden pixel-size widget — built by the window's own builder, so an
    objective pick runs the real ``_on_imaging_scale_changed``. The pixel-size widget is made the way
    ``_build_pipeline_params_section`` makes it (3 decimals: 0.933 must not read back as 0.93)."""
    from qtpy.QtWidgets import QDoubleSpinBox, QVBoxLayout, QWidget
    from raman.targeting import targeting_window as _tw
    host = QWidget()
    px = QDoubleSpinBox()
    px.setRange(0.001, 100.0)
    px.setDecimals(3)
    px.setValue(0.363)
    f._pxsz_spin = px
    _tw.TargetingWindow._build_imaging_scale_section(f, QVBoxLayout(host))
    f._scale_host = host                     # kept alive with the panel
    return f


def _pick_objective(f, label):
    combo = f._imaging_obj_combo
    combo.setCurrentIndex(combo.findText(label))


def test_the_well_diameter_entry_starts_NOT_SET_because_a_default_is_not_a_measurement(_app):
    """Measured in the running app on the 2026-09-20 culture array: the entry's untouched 6.00 mm, over
    the 3,132 px those wells measure, became the slide's scale (1.9157 µm/px) the moment Find Wells ran —
    every area moved 6.44x and the debris rule removed 10 objects instead of 805. The operator does not
    know that slide's well diameter. A number nobody entered is not a statement about the slide."""
    f, _cov, _host = _panel()
    spin = f._slide_wells_diameter_mm
    assert spin.value() == spin.minimum() == 0.0, "the entry must start empty, not at 6.00 mm"
    assert spin.text() == "Not set", f"an empty entry must say so, not read 0.00 mm: {spin.text()!r}"
    assert spin.decimals() >= 2
    assert "mm" in spin.suffix() or "millimetre" in spin.toolTip()


def test_find_wells_never_replaces_the_objective_the_operator_picked(_app, monkeypatch):
    """The dry run's finding, reproduced: the operator picks 10x (0.754884 µm/px from the Keyence table)
    and Find Wells replaced it with the wells' 1.9157, announced only in the status log while the green
    scale label kept reading 0.7549. Re-picking the objective restored it, and the NEXT Find Wells put
    1.9157 back. Detecting the wells is not the operator choosing a scale."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)")))
    assert f._fitted_mean_radius() == pytest.approx(3298.8), "control: the wells WERE found and fitted"
    assert measurement_scale(f._state) == (pytest.approx(_OBJ_10X), "objective")
    assert not any("replaces" in line for line in f._logged), f._logged
    _find_wells_again(f, monkeypatch, _WELLS)             # a second press, as the dry run did
    assert measurement_scale(f._state) == (pytest.approx(_OBJ_10X), "objective")
    assert "0.7549" in f._lbl_bf_scale.text() and "objective" in f._lbl_bf_scale.text()


def test_entering_the_well_diameter_puts_the_wells_in_force_and_the_panel_says_what_it_replaced(
        _app, monkeypatch):
    """The operator's entry IS the request, so it takes effect at once — and everything that shows or
    uses a pixel size follows it: the panel's summary, the green scale label, and the hidden pixel-size
    widget that the scale bar and the segmentation diameter are converted through. What it replaced is
    stated in the panel, with the two disagreeing by a number the operator can judge."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)")))
    f._slide_region_rows[0][1].setCurrentIndex(1)       # name a well, so the summary reports sizes
    f._slide_wells_diameter_mm.setValue(6.00)
    assert measurement_scale(f._state) == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")
    assert f._state.get("um_per_px") is None, "a scale, never a registration"
    assert any("0.7549" in line and "objective" in line and "replaces" in line
               for line in f._logged), f._logged
    said = f._slide_regions_summary_lbl.text()
    assert f"in force: {_WELL_UPP:.4f} µm/px" in said, said
    assert "6.00 mm" in said and "entered" in said, said
    assert f"{_OBJ_10X:.4f} µm/px" in said and "imaging objective" in said, \
        f"the panel must say what the wells replaced: {said}"
    pct = 100.0 * abs(_WELL_UPP - _OBJ_10X) / _OBJ_10X
    assert f"{pct:.0f}%" in said, f"the disagreement is the cross-check, as a number: {said}"
    assert f._pxsz_spin.value() == pytest.approx(_WELL_UPP, abs=5e-4), \
        "the scale bar and the cell diameter are still being converted at the objective's scale"
    assert f"{_WELL_UPP:.4f} µm/px" in f._lbl_bf_scale.text(), f._lbl_bf_scale.text()
    assert "objective" not in f._lbl_bf_scale.text(), "the green label still names the objective"


def test_a_re_picked_objective_survives_the_next_find_wells_and_the_summary_describes_IT(
        _app, monkeypatch):
    """Measured: after the re-pick the summary still read "These wells imply 1.9157 µm/px … Every cell
    area on this slide is reported in µm² through it" while 0.754884 was what was in force — its words
    came from the wells, not from ``measurement_scale``. It now states the scale in force and its source,
    and keeps the wells' number as the cross-check it is."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)")))
    f._slide_region_rows[0][1].setCurrentIndex(1)
    f._slide_wells_diameter_mm.setValue(6.00)
    assert measurement_scale(f._state)[1] == "well_geometry", "control: the entry put the wells in force"
    _pick_objective(f, "20× (0.45)")
    _pick_objective(f, "10× (0.3)")                       # the re-pick, exactly as the dry run did it
    assert measurement_scale(f._state) == (pytest.approx(_OBJ_10X), "objective")
    # Read AT ONCE, with nothing in between: the adversarial review found the summary still naming the
    # wells' 0.9244 here, while the objective was in force, because the objective handler never
    # re-rendered it — read only after the next Find Wells, which refreshes the panel, this could not
    # be seen.
    said = f._slide_regions_summary_lbl.text()
    assert f"in force: {_OBJ_10X:.4f} µm/px" in said and "imaging objective" in said, \
        f"the summary still describes a scale that is not in force: {said}"
    _find_wells_again(f, monkeypatch, _WELLS)
    assert measurement_scale(f._state) == (pytest.approx(_OBJ_10X), "objective"), \
        "the next Find Wells put the wells' scale back over the operator's objective"
    said = f._slide_regions_summary_lbl.text()
    assert f"in force: {_OBJ_10X:.4f} µm/px" in said and "imaging objective" in said, said
    pct = 100.0 * abs(_WELL_UPP - _OBJ_10X) / _OBJ_10X
    assert f"{_WELL_UPP:.4f} µm/px" in said and f"{pct:.0f}%" in said, \
        f"the entered diameter's scale is the cross-check against the objective: {said}"


def test_a_diameter_entered_BEFORE_find_wells_takes_effect_when_the_wells_are_found(_app, monkeypatch):
    """Filling in the form and then pressing the button is the natural order, and the entry is still the
    operator's request: it is carried out the moment there are wells to measure — unless the operator
    chose a scale in between, which then stands."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)"), g._slide_wells_diameter_mm.setValue(6.00)))
    assert measurement_scale(f._state) == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")
    assert any("replaces" in line and "0.7549" in line for line in f._logged), f._logged

    # Carried out ONCE: re-picking the objective afterwards puts back the very scale the held request
    # was made over, and the next Find Wells must not read that as the request still standing.
    _pick_objective(f, "20× (0.45)")
    _pick_objective(f, "10× (0.3)")
    _find_wells_again(f, monkeypatch, _WELLS)
    assert measurement_scale(f._state) == (pytest.approx(_OBJ_10X), "objective")

    # A scale chosen AFTER the entry is the operator's later word, and the wells do not override it.
    g, _cov2, _host2 = _find_wells(_app, monkeypatch, before=lambda h: (
        _scale_readouts(h), h._slide_wells_diameter_mm.setValue(6.00), _pick_objective(h, "10× (0.3)")))
    assert measurement_scale(g._state) == (pytest.approx(_OBJ_10X), "objective")


def test_a_wells_scale_in_force_follows_the_wells_when_they_are_found_again(_app, monkeypatch):
    """The one thing a change to the circles may do to the scale: a wells scale already in force is the
    entered diameter over the wells, so when the wells are re-measured the number follows them — the
    source stays the operator's choice. 6 mm over a 3,000 px radius is exactly 1.0 µm/px."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch)
    f._slide_wells_diameter_mm.setValue(6.00)
    assert measurement_scale(f._state) == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")
    _find_wells_again(f, monkeypatch, [{**w, "r": 3000.0} for w in _WELLS])
    assert measurement_scale(f._state) == (pytest.approx(1.0), "well_geometry")


def test_what_the_wells_replaced_on_ANOTHER_image_is_neither_claimed_nor_put_back(_app, monkeypatch):
    """The replaced scale is remembered with its image. A wells scale that arrives on another image by
    another route (a well opened from the experiment restores it from the well's record) replaced
    nothing there, and emptying the entry must not resurrect the first image's objective."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, state={"bf_path": "slide_one.tif"}, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)")))
    f._slide_region_rows[0][1].setCurrentIndex(1)
    f._slide_wells_diameter_mm.setValue(6.00)
    assert f"{_OBJ_10X:.4f} µm/px" in f._slide_regions_summary_lbl.text(), "control: said on its own image"
    f._state["bf_path"] = "slide_two.tif"                 # another image, its wells scale restored
    f._refresh_slide_regions_summary()
    assert f"{_OBJ_10X:.4f} µm/px" not in f._slide_regions_summary_lbl.text()
    f._slide_wells_diameter_mm.setValue(0.0)
    assert measurement_scale(f._state) == (None, None)


def test_clearing_the_well_diameter_withdraws_its_scale_and_puts_back_what_it_replaced(_app, monkeypatch):
    """An entry the operator has emptied can no longer be the source of every area on the slide — a save
    would then store "not set" beside a scale derived from it, and the reopen would lose the scale."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)")))
    f._slide_wells_diameter_mm.setValue(6.00)
    assert measurement_scale(f._state)[1] == "well_geometry", "control"
    f._slide_wells_diameter_mm.setValue(0.0)              # back to "Not set"
    assert measurement_scale(f._state) == (pytest.approx(_OBJ_10X), "objective")
    assert "0.7549" in f._lbl_bf_scale.text() and "objective" in f._lbl_bf_scale.text()
    assert any("withdrawn" in line for line in f._logged), f._logged
    # With nothing to put back, the slide has no pixel size again — never the withdrawn one.
    g, _cov2, _host2 = _find_wells(_app, monkeypatch)
    g._slide_wells_diameter_mm.setValue(6.00)
    g._slide_wells_diameter_mm.setValue(0.0)
    assert measurement_scale(g._state) == (None, None)


def _type_into(spin, text):
    """Select everything in ``spin`` and type ``text`` then Enter — KEY EVENTS, the way an operator
    edits the entry, not ``setValue``: the two do not reach the same signals (clear_entry_probe)."""
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    QTest.keyClick(spin, Qt.Key_A, Qt.ControlModifier)
    if text:
        QTest.keyClicks(spin, text)
    else:
        QTest.keyClick(spin, Qt.Key_Delete)
    QTest.keyClick(spin, Qt.Key_Return)


def test_the_way_back_to_the_wells_the_summary_names_is_one_the_entry_responds_to(_app, monkeypatch):
    """The summary told the operator to "clear the well diameter and enter it again". Measured with key
    events (clear_entry_probe): select all, Delete, Enter puts 6.00 mm straight back with no
    valueChanged, and retyping the same number emits nothing — so an operator who followed it believed
    the wells were now the ruler and nothing had changed. The summary names the gesture that works, and
    it is driven here with the keyboard, both from the objective in force and from no scale at all."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)")))
    f._slide_region_rows[0][1].setCurrentIndex(1)
    spin = f._slide_wells_diameter_mm
    _type_into(spin, "6")
    _pick_objective(f, "20× (0.45)")
    _pick_objective(f, "10× (0.3)")                       # the objective in force, the entry kept
    assert measurement_scale(f._state)[1] == "objective", "control"
    said = f._slide_regions_summary_lbl.text()
    assert "type 0" in said, f"the summary must name a gesture the entry responds to: {said}"
    # The gesture the old wording invited does nothing — the reason for the new one.
    _type_into(spin, "")
    assert spin.value() == pytest.approx(6.00) and measurement_scale(f._state)[1] == "objective"
    # Followed as worded: 0, which reads Not set, then the diameter again.
    _type_into(spin, "0")
    assert spin.text() == "Not set", spin.text()
    _type_into(spin, "6")
    assert measurement_scale(f._state) == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")

    # The other sentence that sends the operator to the entry: an entry nothing is using (carried from
    # another image — set here with its signal blocked, as a new bright field leaves it).
    g, _cov2, _host2 = _find_wells(_app, monkeypatch)
    g._slide_region_rows[0][1].setCurrentIndex(1)
    g._slide_wells_diameter_mm.blockSignals(True)
    g._slide_wells_diameter_mm.setValue(6.00)
    g._slide_wells_diameter_mm.blockSignals(False)
    g._refresh_slide_regions_summary()
    said = g._slide_regions_summary_lbl.text()
    assert "nothing is using it yet" in said and "type 0" in said, said
    _type_into(g._slide_wells_diameter_mm, "0")
    _type_into(g._slide_wells_diameter_mm, "6")
    assert measurement_scale(g._state) == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")


# ---- the well-slide cell diameter arrives with the first scale in force -----------------------------

def _seg_readouts(f):
    """Give the stand-in panel the window's cell-diameter pair — pixels, and µm — wired as the Segment
    Cells section wires them, and the per-well checkbox whose sync offers the well-slide defaults.
    Needs ``_scale_readouts`` first: a new pixel size re-derives the pixels from the µm."""
    from qtpy.QtWidgets import QCheckBox, QDoubleSpinBox, QSpinBox
    px = QSpinBox()
    px.setRange(0, 400)
    px.setKeyboardTracking(False)
    um = QDoubleSpinBox()
    um.setRange(0.0, 500.0)
    um.setDecimals(1)
    um.setKeyboardTracking(False)
    f._seg_mosaic_diam, f._seg_mosaic_diam_um = px, um
    px.valueChanged.connect(f._on_seg_diam_px_changed)
    um.valueChanged.connect(f._on_seg_diam_um_changed)
    f._pxsz_spin.valueChanged.connect(f._on_pixel_size_changed_for_diam)
    f._chk_seg_by_region = QCheckBox("Segment each coverslip separately")
    return f


_MM_AT_VALIDATED = 6.16   # over the fixture's 6,597.6 px wells: 0.93367 µm/px, the scale 90 px was measured at


@pytest.mark.parametrize("objective_first", [False, True], ids=["well_diameter", "objective_then_well_diameter"])
def test_the_cell_diameter_default_arrives_with_the_first_measured_scale_after_the_wells_are_named(
        _app, monkeypatch, objective_first):
    """The order gui_flows.flow_slide_wells itself uses — Find Wells, name the wells, THEN enter the
    diameter — offered the default with no scale in force, left it at auto, and never offered it again:
    measured in a fresh app (drive_order), the diameter stayed 0 with 0.9244 µm/px in force. The default
    is now OWED to the image and paid at the first MEASURED scale in force: 90 px at the validated 0.933.

    Until 2026-09-21 the objective's 0.755 paid it too, at 111 px. The objective pick is the table's number,
    not a measurement (24% off the 18-well slide's measured scale), so now it pays nothing: the default stays
    auto and owed, and the well diameter entered afterwards pays it."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _seg_readouts(g)))
    f._slide_region_rows[0][1].setCurrentIndex(1)         # named, with no scale in force
    assert f._seg_mosaic_diam.value() == 0, "control: no scale, so the default is not yet in pixels"
    f._refresh_slide_regions_summary()                    # a drag, a landmark: the panel refreshes...
    f._refresh_slide_regions_summary()
    assert sum("left at auto" in m for m in f._logged) == 1,         f"...and a debt with no scale to pay it is said once, not on every refresh: {f._logged}"
    if objective_first:
        _pick_objective(f, "10× (0.3)")
        assert measurement_scale(f._state)[1] == "objective", "control: the objective's scale is in force"
        assert f._seg_mosaic_diam.value() == 0, "the objective's table value paid the cell diameter"
        f._refresh_slide_regions_summary()
        assert sum("left at auto" in m for m in f._logged) == 1, \
            f"the debt is still owed, and said once, not again on every refresh under the objective: {f._logged}"
    f._slide_wells_diameter_mm.setValue(_MM_AT_VALIDATED)
    assert f._seg_mosaic_diam.value() == 90, "the default was not paid when a measured scale came into force"
    assert f._seg_mosaic_diam_um.value() == pytest.approx(84.0, abs=0.5)
    assert any("cell diameter set to 90 px" in m for m in f._logged), f._logged


@pytest.mark.parametrize("field", ["µm", "px"])
def test_a_diameter_the_operator_chose_while_the_default_was_owed_is_never_overwritten(
        _app, monkeypatch, field):
    """The debt is the app's, and the operator settles it by choosing: a size typed in either field, even
    a deliberate return to auto, must not be replaced when the scale arrives — the same rule as the
    default itself, which is never pushed back at an operator who undid it."""
    f, _cov, _host = _find_wells(_app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _seg_readouts(g)))
    f._slide_region_rows[0][1].setCurrentIndex(1)         # the default is owed
    spin = f._seg_mosaic_diam_um if field == "µm" else f._seg_mosaic_diam
    spin.setValue(50)                                     # the operator sizes the cells...
    spin.setValue(0)                                      # ...then chooses auto on purpose
    f._slide_wells_diameter_mm.setValue(_MM_AT_VALIDATED)
    assert f._state.get("image_um_per_px_source") == "well_geometry", "control: a scale is in force"
    assert f._seg_mosaic_diam.value() == 0, "the operator's auto was overwritten by the owed default"


# ---- a reopen puts back the scale that was in force, and no other ----------------------------------

def _saved_manifest(f, tmp_path, monkeypatch):
    """The manifest the REAL ``_save_session`` assembles over panel ``f``'s state and entries, through
    JSON as it reaches the bundle. Everything else a save reads is a mock."""
    import json
    from unittest.mock import MagicMock

    import numpy as np

    from raman.core import qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin
    bf = tmp_path / "slide_bright_field.png"
    bf.write_bytes(b"")          # only its existence is checked here; the byte read is the worker's job
    f._state["bf_img"] = np.zeros((120, 100), dtype=float)
    f._state["bf_path"] = str(bf)
    f._state["session_path"] = str(tmp_path / "slide.zip")   # already named, so no Save-As dialog
    ns = MagicMock()
    ns._state = f._state
    ns._slide_wells_diameter_mm = f._slide_wells_diameter_mm
    ns._pxsz_spin = f._pxsz_spin
    # The REAL method, not the mock's auto-attribute: whether a wells scale is saved as its source alone
    # asks whether this image carries a FITTED circle to re-derive it over, and a MagicMock answers "yes"
    # to that question whatever the panel holds — so the control below would pass with no ruler at all.
    ns._fitted_mean_radius = f._fitted_mean_radius
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    SessionMixin._save_session(ns)
    return json.loads(json.dumps(ns._write_session_zip.call_args[0][0]["manifest"], default=str))


def _reopened(manifest, slot=None):
    """A fresh panel, with the window's real scale readouts and an EMPTY scale slot — what
    ``_apply_bf_loaded`` leaves for a session's decoded bright field with no scale of its own, or
    ``slot`` = ``(um_per_px, source)`` for one that carries one — given ``manifest`` through the REAL
    ``_restore_params``. The restore targets unrelated to the scale are mocks."""
    from unittest.mock import MagicMock
    g, _cov, host = _panel({} if slot is None else {"image_um_per_px": slot[0],
                                                    "image_um_per_px_source": slot[1]})
    _scale_readouts(g)
    g._host = host
    for name in ("_blank_spin", "_pts_per_cell_spin", "_max_per_well_spin", "_accuracy_limit_spin",
                 "_laser_power_spin",
                 "_acq_obj_combo", "_integration_spin", "_accum_spin", "_focal_tile_spin",
                 "_out_csv_edit", "_restore_seg_params"):
        setattr(g, name, MagicMock())
    g._restore_params({}, manifest, [], "slide.zip")
    return g


def _objective_then_entry_then_objective(app, monkeypatch):
    """drive_reopen's order: 10x picked, the wells found and named, 6.00 mm entered (the wells in force),
    then 10x re-picked — the objective in force, the entry kept as its cross-check."""
    from raman.imaging.image_scale import measurement_scale
    f, _cov, host = _find_wells(app, monkeypatch, before=lambda g: (
        _scale_readouts(g), _pick_objective(g, "10× (0.3)")))
    f._host = host
    f._slide_region_rows[0][1].setCurrentIndex(1)
    f._slide_wells_diameter_mm.setValue(6.00)
    assert measurement_scale(f._state)[1] == "well_geometry", "control: the entry put the wells in force"
    _pick_objective(f, "20× (0.45)")
    _pick_objective(f, "10× (0.3)")
    assert measurement_scale(f._state) == (pytest.approx(_OBJ_10X), "objective")
    return f


def test_a_session_saved_with_the_OBJECTIVE_in_force_reopens_with_the_objective_not_the_wells(
        _app, monkeypatch, tmp_path):
    """Measured in the running app (drive_reopen): 0.22 mm entered, then 10x re-picked, so the objective's
    0.7549 µm/px was in force and the summary said so. Saved and reopened, the WELLS' 0.9244 was in
    force: the manifest carried the entry but not which scale stood, and the reopen derived the wells'
    scale into the empty slot whenever the entry was set — every area x1.50, and on the culture array
    the 6.44x switch this item exists to stop. The pixel-size widget stayed at 0.755 beside it, so the
    segmentation diameter's µm readout was converted at a scale that was not in force."""
    from raman.imaging.image_scale import measurement_scale
    manifest = _saved_manifest(_objective_then_entry_then_objective(_app, monkeypatch),
                               tmp_path, monkeypatch)
    g = _reopened(manifest)
    assert g._slide_wells_diameter_mm.value() == pytest.approx(6.00), "control: the entry came back"
    assert g._fitted_mean_radius() is not None, "control: so did the wells it could be derived over"
    assert measurement_scale(g._state) == (pytest.approx(_OBJ_10X), "objective"), \
        "the reopen put a different scale in force from the one the session was saved with"
    assert f"{_OBJ_10X:.4f} µm/px" in g._lbl_bf_scale.text() and "objective" in g._lbl_bf_scale.text()
    assert g._pxsz_spin.value() == pytest.approx(_OBJ_10X, abs=5e-4), \
        "the widget the diameter is converted through must hold the scale in force"
    said = g._slide_regions_summary_lbl.text()
    assert f"in force: {_OBJ_10X:.4f} µm/px" in said and "imaging objective" in said, said
    # Picked over a file's own scale, the objective is still what the data were judged by: it comes back
    # over the metadata the decoded bright field puts in the slot, rather than quietly swapped for it.
    h = _reopened(manifest, slot=(0.698, "image_metadata"))
    assert measurement_scale(h._state) == (pytest.approx(_OBJ_10X), "objective")


def test_a_wells_scale_with_no_diameter_to_rederive_it_from_is_saved_as_its_number_and_comes_back(
        _app, monkeypatch, tmp_path):
    """Where the two rules for saving a wells scale meet.

    Saved as its SOURCE only when the manifest can re-derive it — a stated well diameter over the saved
    circles (one measured number in one place). But a well cut from a PDMS slide carries the slide's
    wells scale and NO diameter of its own, so for it the number must be saved, or the well opened, saved
    and reopened loses the slide's scale. The two fixes that wrote these rules each saved their own pair
    of keys into one dict literal, and Python kept the second pair silently.
    """
    from raman.imaging.image_scale import measurement_scale
    # The control: with a diameter stated over the circles, the number is not stored — it is re-derived.
    f, _cov, _host = _find_wells(_app, monkeypatch, before=_scale_readouts)
    f._slide_region_rows[0][1].setCurrentIndex(1)
    f._slide_wells_diameter_mm.setValue(6.00)
    derivable = _saved_manifest(f, tmp_path, monkeypatch)
    assert derivable["image_um_per_px_source"] == "well_geometry"
    assert derivable["image_um_per_px"] is None, "a re-derivable wells scale is stored in ONE place"
    assert measurement_scale(_reopened(derivable)._state)         == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")

    # The case under test: the slide's wells scale is in force, but this image states no diameter —
    # exactly an opened slide-cut well. A DISTINCT number, so a value re-derived from anything else fails.
    g, _cov2, _host2 = _find_wells(_app, monkeypatch, before=_scale_readouts)
    g._slide_region_rows[0][1].setCurrentIndex(1)
    g._slide_wells_diameter_mm.blockSignals(True)
    g._slide_wells_diameter_mm.setValue(0.0)            # "Not set": nothing to re-derive from
    g._slide_wells_diameter_mm.blockSignals(False)
    g._state["image_um_per_px"] = 1.2345
    g._state["image_um_per_px_source"] = "well_geometry"
    carried = _saved_manifest(g, tmp_path, monkeypatch)
    assert carried["image_um_per_px_source"] == "well_geometry"
    assert carried["image_um_per_px"] == pytest.approx(1.2345),         "a wells scale that cannot be re-derived must be saved as its number"
    assert measurement_scale(_reopened(carried)._state) == (pytest.approx(1.2345), "well_geometry"),         "a slide-cut well lost the slide's scale on reopen"


def test_a_wells_scale_with_no_FITTED_circle_to_rederive_it_over_is_saved_as_its_number(
        _app, monkeypatch, tmp_path):
    """The other half of "can this manifest re-derive it": a stated diameter and some circles are not
    enough — the millimetres need a FITTED circle to be divided by (``_fitted_mean_radius``, the one gate
    between the outlines and this slide's pixel size). Dragging every outline by hand leaves the slide
    with no ruler; a well cut from a slide has the same problem for a different reason, since its bundle
    carries its own circle but no region row at all. Either way the standing number must be written down,
    or the reopen puts back no scale and every cell area reads "—"."""
    f, _cov, _host = _find_wells(_app, monkeypatch, before=_scale_readouts)
    f._slide_region_rows[0][1].setCurrentIndex(1)
    f._slide_wells_diameter_mm.setValue(6.00)
    assert f._fitted_mean_radius() is not None, "control: the wells were fitted, so it IS derivable"
    assert f._state["image_um_per_px"] == pytest.approx(_WELL_UPP, abs=1e-9), "control: and in force"
    for _roi, _combo, row in f._slide_region_rows:      # the operator drags both outlines: no fit left
        row._well_circle = {**row._well_circle, "operator_edited": True}
    assert f._fitted_mean_radius() is None, "control: nothing measured is left to divide the mm by"
    assert f._slide_wells_diameter_mm.value() == pytest.approx(6.00) and f._state["slide_region_wells"]
    man = _saved_manifest(f, tmp_path, monkeypatch)
    assert man["image_um_per_px_source"] == "well_geometry"
    assert man["image_um_per_px"] == pytest.approx(_WELL_UPP, abs=1e-9), (
        "a wells scale with no fitted circle to re-derive it over must be saved as its number")


def test_a_session_saved_with_NO_scale_in_force_reopens_with_none_though_its_entry_is_set(
        _app, monkeypatch, tmp_path):
    """drive_scale I2: an entry carried over from slide one was saved on slide two with no scale in force
    — the summary said "nothing is using it yet" — and reopened with 0.9244 µm/px in force, labelled
    "from the 0.22 mm well diameter you entered", beside a widget at the 0.363 placeholder."""
    from raman.imaging.image_scale import measurement_scale
    # The control: the same slide saved with the wells IN force reopens with them, re-derived.
    f, _cov, _host = _find_wells(_app, monkeypatch, before=_scale_readouts)
    f._slide_region_rows[0][1].setCurrentIndex(1)
    f._slide_wells_diameter_mm.setValue(6.00)
    in_force = _saved_manifest(f, tmp_path, monkeypatch)
    assert measurement_scale(_reopened(in_force)._state) \
        == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")
    # A wells scale is saved as its SOURCE: its number lives in the millimetres over the circles.
    assert in_force["image_um_per_px_source"] == "well_geometry"
    assert in_force["image_um_per_px"] is None

    # Carried, not entered: a new bright field leaves the entry as it was, so set it signal-blocked.
    g, _cov2, _host2 = _find_wells(_app, monkeypatch, before=_scale_readouts)
    g._slide_region_rows[0][1].setCurrentIndex(1)
    g._slide_wells_diameter_mm.blockSignals(True)
    g._slide_wells_diameter_mm.setValue(6.00)
    g._slide_wells_diameter_mm.blockSignals(False)
    assert measurement_scale(g._state) == (None, None), "control: the entry is set and nothing uses it"
    unused = _saved_manifest(g, tmp_path, monkeypatch)
    h = _reopened(unused)
    assert h._slide_wells_diameter_mm.value() == pytest.approx(6.00), "control: the entry came back"
    assert measurement_scale(h._state) == (None, None), \
        "a session saved with no scale in force reopened with the wells' scale in force"
    assert h._lbl_bf_scale.isHidden(), h._lbl_bf_scale.text()

    # Saved before the source was: it reopens as those sessions always did, from the entry — a reopen
    # cannot tell an untouched default from a typed one, and that is the scale their data were judged by.
    legacy = {k: v for k, v in unused.items() if not k.startswith("image_um_per_px")}
    assert measurement_scale(_reopened(legacy)._state)[1] == "well_geometry"

    # A number whose origin was never recorded is not evidence, and is not put back; nor is a source
    # that arrives without its number.
    unrecorded = {**unused, "image_um_per_px": 0.5, "image_um_per_px_source": None}
    assert measurement_scale(_reopened(unrecorded)._state) == (None, None)
    no_number = {**unused, "image_um_per_px": None, "image_um_per_px_source": "objective"}
    assert measurement_scale(_reopened(no_number)._state) == (None, None)


def test_the_wells_own_geometry_gives_the_slide_its_pixel_size(_app, monkeypatch):
    """The measurement the app was missing. Both real well slides carry no scale — no metadata, no
    sidecar — so every area column read "—" and the debris rule's µm² cutoffs could not be applied. The
    wells are a ruler: the operator states the moulded size, the detector measures it in pixels."""
    f, _cov, _host = _find_wells(_app, monkeypatch)
    assert f._state.get("image_um_per_px") is None, "control: detecting the wells alone gives no scale"
    f._slide_region_rows[0][1].setCurrentIndex(1)
    said = f._slide_regions_summary_lbl.text()
    assert "No pixel size is in force" in said and "enter the well diameter" in said, \
        f"a slide with no scale must say so and name what to do next: {said}"
    f._slide_wells_diameter_mm.setValue(6.00)
    assert f._state["image_um_per_px"] == pytest.approx(_WELL_UPP, abs=1e-9)
    assert f._state["image_um_per_px_source"] == "well_geometry"
    # A SCALE, not a registration: um_per_px is the landmark fit and four export interlocks read it as
    # "is this mount registered". A well size typed into a spin box may never satisfy them.
    assert f._state.get("um_per_px") is None
    from raman.imaging.image_scale import measurement_scale
    assert measurement_scale(f._state) == (pytest.approx(_WELL_UPP, abs=1e-9), "well_geometry")


def test_a_different_well_size_re_derives_the_scale_without_another_detection(_app, monkeypatch):
    """The entry is the operator's statement about the slide, so changing it has to move the scale —
    with a factor that follows the millimetres, which is what catches a diameter/radius slip."""
    f, _cov, _host = _find_wells(_app, monkeypatch)
    f._slide_wells_diameter_mm.setValue(12.00)
    assert f._state["image_um_per_px"] == pytest.approx(2.0 * _WELL_UPP, abs=1e-9)
    f._slide_wells_diameter_mm.setValue(3.00)
    assert f._state["image_um_per_px"] == pytest.approx(0.5 * _WELL_UPP, abs=1e-9)


def test_the_derived_scale_and_the_entry_it_came_from_are_BOTH_on_screen(_app, monkeypatch):
    """A wrong well size silently scales every cell area on the slide, so the number and its origin are
    shown where the operator is already looking. And the measured diameter is reported in PIXELS while
    this scale stands: printed in mm through a scale derived from that same diameter it would echo the
    entry back as though the app had measured it."""
    f, _cov, _host = _find_wells(_app, monkeypatch)
    f._slide_wells_diameter_mm.setValue(6.00)
    f._slide_region_rows[0][1].setCurrentIndex(1)           # name a well, so the summary reports sizes
    f._sync_slide_regions_from_boxes()
    said = f._slide_regions_summary_lbl.text()
    assert f"{_WELL_UPP:.4f} µm/px" in said, said
    assert "6.00 mm" in said and "entered" in said, said
    assert f"{_WELL_D_PX:,.0f} px across" in said, "the diameter is the measurement; mm would be circular"


def test_an_image_that_carries_its_OWN_scale_is_not_overwritten_by_the_wells(_app, monkeypatch):
    """File metadata is authoritative and downsample-proof (it divides the physical span by the same
    image's pixel count), so the wells do not replace it — they are reported beside it, with the
    disagreement, because on a slide that has both, one of the two is wrong about something."""
    f, _cov, _host = _find_wells(_app, monkeypatch, state={
        "image_um_per_px": 0.404806, "image_um_per_px_source": "image_metadata"})
    f._slide_wells_diameter_mm.setValue(6.00)           # even the operator's entry does not replace it
    assert f._state["image_um_per_px"] == pytest.approx(0.404806)
    assert f._state["image_um_per_px_source"] == "image_metadata"
    f._slide_region_rows[0][1].setCurrentIndex(1)
    f._sync_slide_regions_from_boxes()
    said = f._slide_regions_summary_lbl.text()
    assert "0.4048 µm/px" in said and f"{_WELL_UPP:.4f} µm/px" in said, said
    assert "check" in said.lower(), "a disagreement the operator is not asked to look at is not a check"


def test_a_slide_with_no_fitted_wells_is_given_NO_pixel_size(_app):
    """A coverslip slide has no round wells and no ruler on it. Deriving a scale from the boxes the
    operator drew — whose size is a framing choice, not a moulded dimension — would invent one."""
    f, _cov, _host = _panel()
    f._slide_wells_diameter_mm.setValue(6.00)
    f._apply_well_geometry_scale()
    assert f._state.get("image_um_per_px") is None
    assert f._state.get("image_um_per_px_source") is None


def test_a_reopened_slide_puts_the_MILLIMETRES_BACK_and_does_not_rescale_at_the_default(_app):
    """The entry is not saved; the scale it produced is (``image_um_per_px`` is a savable key). So a
    reopened session would show the 6.00 mm default beside a scale derived from another size, and the
    next circle nudge would re-derive AT 6.00 and silently rescale every cell area on the slide. The two
    saved numbers invert exactly, so the entry is put back from them."""
    circle = {"kind": "circle", "cx": 400.0, "cy": 400.0, "r": 120.0,
              "fit": {"rms_px": 0.2, "inlier_frac": 1.0, "radius_fixed": False}}
    f, _cov, _host = _panel({"slide_regions": {"A1": (280, 280, 240, 240)},
                             "slide_region_wells": {"A1": circle},
                             "image_um_per_px": 0.9167638980474095,
                             "image_um_per_px_source": "well_geometry"})
    f._restore_region_boxes()
    assert f._slide_wells_diameter_mm.value() == pytest.approx(0.22), \
        "the millimetres that produced the restored scale must come back with it"
    # The saved scale is the one that judged the data, and reopening must not move it AT ALL — not even
    # by the 0.01% that re-deriving it through the entry's two decimals would cost.
    assert f._state["image_um_per_px"] == 0.9167638980474095
    # An edit to the geometry is the operator acting, and re-derives at the millimetres now shown: the
    # entry's own granularity, which is 0.02% in area and far inside the ~1.6% the diameter is fitted to.
    f._sync_slide_regions_from_boxes()
    assert f._state["image_um_per_px"] == pytest.approx(0.9167638980474095, rel=1e-3)
    assert f._state["image_um_per_px_source"] == "well_geometry"


def test_a_restored_scale_from_ANOTHER_source_leaves_the_entry_alone(_app):
    """Only a well-geometry scale can be inverted into a well size. A landmark fit or a file's own
    metadata says nothing about how big the wells were moulded, so reading a diameter out of one would
    invent an entry the operator never made.

    0.698 µm/px is the real half-res stitched montage's own metadata scale, and it is chosen so the
    inversion WOULD land inside the entry's range (0.698 x 240 px = 0.17 mm). With a scale whose
    inversion falls outside that range the range check alone keeps the entry at 6.00, and this test would
    pass for a panel that had no source guard at all — measured: removing the guard left it green.
    The entry starts "Not set", and must still read that after the restore."""
    circle = {"kind": "circle", "cx": 400.0, "cy": 400.0, "r": 120.0,
              "fit": {"rms_px": 0.2, "inlier_frac": 1.0, "radius_fixed": False}}
    f, _cov, _host = _panel({"slide_regions": {"A1": (280, 280, 240, 240)},
                             "slide_region_wells": {"A1": circle},
                             "image_um_per_px": 0.698,
                             "image_um_per_px_source": "image_metadata"})
    spin = f._slide_wells_diameter_mm
    assert spin.minimum() <= 0.698 * 240.0 / 1000.0 <= spin.maximum(), \
        "control: the inversion this guard refuses is one the entry could otherwise hold"
    f._restore_region_boxes()
    assert spin.value() == 0.0, "a diameter the operator never entered was read out of the metadata"
    assert f._state["image_um_per_px"] == pytest.approx(0.698), "and that scale still stands"


def test_a_reopened_slide_ADOPTS_the_scale_its_own_wells_imply(_app):
    """The state the manifest ACTUALLY produces: the circles and the millimetres come back, the derived
    µm/px was never saved. Nothing on the reopen path adopted it, so ``measurement_scale`` returned
    (None, None) — every area column in Gate and Counts "—" and Remove Debris refusing for want of a
    pixel size — while this panel's summary told the operator the scale was in force and the debris
    cutoff converted through it. The live sync adopts it after every edit to the outlines; a reopen has
    to do the same, or the rule is dead until the operator happens to nudge a circle.

    4.80 mm is DISTINCT from the 6.00 mm default (and gives a round 20 µm/px over these 240 px), so a
    reopen that re-derives at the default fails here instead of passing on the default's own number.
    """
    from raman.imaging.image_scale import measurement_scale
    from raman.targeting.targeting_session import SessionMixin
    circle = {"kind": "circle", "cx": 400.0, "cy": 400.0, "r": 120.0,
              "fit": {"rms_px": 0.2, "inlier_frac": 1.0, "radius_fixed": False}}
    f, _cov, _host = _panel()
    _scale_readouts(f)
    f._pxsz_spin.setValue(19.5)                        # the pixel size the session saved
    assert measurement_scale(f._state) == (None, None), \
        "control: the manifest carries no scale keys at all, so the reopen starts with none"
    # The millimetres the manifest does carry, put back the way _restore_params does: signal-blocked,
    # because restoring a statement is not the operator making one.
    f._slide_wells_diameter_mm.blockSignals(True)
    f._slide_wells_diameter_mm.setValue(4.80)
    f._slide_wells_diameter_mm.blockSignals(False)
    # Driven through the REAL restorers, in the order _restore_params calls them.
    SessionMixin._restore_slide_wells(f, {"A1": dict(circle)})
    SessionMixin._restore_slide_regions(f, {"A1": [280, 280, 240, 240]})
    assert measurement_scale(f._state) == (pytest.approx(20.0), "well_geometry")
    assert "20.0000 µm/px" in f._slide_regions_summary_lbl.text()
    assert "20.0000 µm/px" in f._lbl_bf_scale.text(), "the scale in force is named where it is read"
    # ...but the hidden pixel-size widget keeps what the session saved: the recorded segmentation
    # diameter was restored against it, and a new value would re-derive that diameter in pixels.
    assert f._pxsz_spin.value() == pytest.approx(19.5)


def test_the_summary_does_not_claim_a_scale_is_in_force_while_nothing_uses_it(_app):
    """What the panel may say when the wells imply a scale that nothing has adopted. The two messages an
    operator sees have to agree: a summary reading "every cell area on this slide is reported in µm²
    through it" beside a Gate and Counts table of "—" and a Remove Debris refusal teaches them to
    distrust the panel, and it is the panel that is wrong."""
    circle = {"kind": "circle", "cx": 400.0, "cy": 400.0, "r": 120.0,
              "fit": {"rms_px": 0.2, "inlier_frac": 1.0, "radius_fixed": False}}
    f, _cov, _host = _panel({"slide_regions": {"A1": (280, 280, 240, 240)},
                             "slide_region_wells": {"A1": circle}})
    f._slide_wells_diameter_mm.setValue(4.80)
    f._restore_region_boxes()
    # Put the slide back to having no scale, which is the only way to reach the sentence now that a
    # reopen adopts one: the text is what a state with no scale in it may say.
    f._state["image_um_per_px"] = None
    f._state["image_um_per_px_source"] = None
    said = f._well_scale_text()
    assert "20.0000 µm/px" in said and "4.80 mm" in said, said
    assert "nothing is using it yet" in said, said
    assert "450 µm² cutoff is converted with it" not in said, \
        "a scale no area is computed through must not be described as converting the cutoff"
    # The control: with that same scale adopted, the sentence DOES claim the areas and the cutoff.
    f._apply_well_geometry_scale(asked=True)
    assert "450 µm² cutoff is converted with it" in f._well_scale_text()


def test_a_slide_whose_every_circle_WAS_PLACED_BY_HAND_is_given_no_pixel_size(_app):
    """A drag is not a ruler. ``well_size_summary`` falls back to the mean over hand-placed circles —
    the honest answer to "how big are these" — but a scale derived from it puts every cell area on the
    slide, and the debris rule's converted 450 µm² cutoff, on where the operator let go of the mouse,
    recorded as a measurement under provenance ``well_geometry``. Reachable on the real single-well file
    (``Untreated pHDF 10x Single 6 mm PDMS Well.tif``): one detected circle, the operator drags its edge
    out to the wall, and the slide has no fitted circle left."""
    byhand = {"kind": "circle", "cx": 400.0, "cy": 400.0, "r": 120.0, "operator_edited": True,
              "fit": {"rms_px": None, "inlier_frac": None, "radius_fixed": False}}
    f, _cov, _host = _panel({"slide_regions": {"A1": (280, 280, 240, 240)},
                             "slide_region_wells": {"A1": byhand}})
    f._slide_wells_diameter_mm.setValue(6.00)          # the operator's entry, as a reopen restores it
    f._restore_region_boxes()
    assert f._state.get("image_um_per_px") is None, "a hand-placed outline is not a measured diameter"
    assert f._state.get("image_um_per_px_source") is None
    assert f._well_scale_text() == "", "and the summary states no scale it cannot derive"
    # The control: the SAME outline with its fit intact IS a ruler, so this test cannot pass for a
    # panel that derives no scale at all.
    fitted = {**byhand, "operator_edited": False,
              "fit": {"rms_px": 0.2, "inlier_frac": 1.0, "radius_fixed": False}}
    g, _cov2, _host2 = _panel({"slide_regions": {"A1": (280, 280, 240, 240)},
                               "slide_region_wells": {"A1": fitted}})
    g._slide_wells_diameter_mm.setValue(6.00)
    g._restore_region_boxes()
    assert g._state["image_um_per_px"] == pytest.approx(25.0)
    assert g._state["image_um_per_px_source"] == "well_geometry"


def test_the_well_DIAMETER_the_operator_STATED_survives_a_save_and_reload(_app, tmp_path, monkeypatch):
    """The entry is the operator's statement about their own slide, and nothing else in a saved session
    can reconstruct it — the derived µm/px is not in the manifest either. So a reopened slide re-derived
    at the 6.00 mm default, silently rescaling every cell area on it.

    Asserted on the manifest the REAL ``_save_session`` assembles and then back through the REAL
    ``_restore_params``, not on source text: a source match is still satisfied by a commented-out line.
    The restore half also pins the ORDER — the millimetres have to be in the entry before the regions
    restore adopts a scale from them, or the reopen adopts at the default after all.

    5.50 mm is DISTINCT from the default, so an entry that never round-tripped fails here."""
    import json
    from unittest.mock import MagicMock

    import numpy as np

    from raman.core import app_state as _app_state, qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin

    pf, _pcov, _phost = _panel()             # a REAL well-diameter entry, kept alive by _phost
    spin = pf._slide_wells_diameter_mm
    spin.setValue(5.50)

    bf = tmp_path / "slide_bright_field.png"
    bf.write_bytes(b"")          # only its existence is checked here; the byte read is the worker's job
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "slide.zip")   # already named, so no Save-As dialog
    ns._slide_wells_diameter_mm = spin
    # The zip write is the one part of a save that leaves this process; inline, the assertion reads the
    # manifest the main-thread half actually built.
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    SessionMixin._save_session(ns)
    manifest = ns._write_session_zip.call_args[0][0]["manifest"]
    assert manifest["well_diameter_mm"] == pytest.approx(5.50)

    # ...and back in, through JSON (it is serialised into the bundle) and the real restore.
    reopened = MagicMock()
    reopened._state = _app_state.AppState()
    reopened._slide_wells_diameter_mm = spin
    spin.setValue(6.00)                      # the default a reopen would otherwise derive at
    when_regions = {}
    reopened._restore_slide_regions = lambda _rec, **_k: when_regions.setdefault("mm", spin.value())
    serialised = json.loads(json.dumps({"well_diameter_mm": manifest["well_diameter_mm"]}))
    SessionMixin._restore_params(reopened, {}, serialised, [], str(bf))
    assert spin.value() == pytest.approx(5.50), "the millimetres the operator stated must come back"
    assert when_regions["mm"] == pytest.approx(5.50), \
        "and be in the entry BEFORE the regions restore derives this slide's scale from them"


def test_restoring_the_millimetres_does_not_rescale_by_the_OUTGOING_slides_wells(_app):
    """Why that restore is signal-blocked. At that point in the load the canvas still holds the
    PREVIOUS session's outlines — ``_restore_region_boxes`` clears them, and it runs afterwards — so a
    live ``valueChanged`` would derive THIS slide's pixel size from the LAST slide's wells and leave it
    standing, which then also blocks the honest derivation at the end of the restore.

    The outgoing well is r = 500 px against the incoming 3.00 mm, so the wrong answer (3.0000 µm/px) is
    nowhere near any right one."""
    import json
    from unittest.mock import MagicMock

    from raman.core import app_state as _app_state
    from raman.targeting.targeting_session import SessionMixin

    pf, _pcov, _phost = _panel()
    spin = pf._slide_wells_diameter_mm
    prev = {"kind": "circle", "cx": 800.0, "cy": 800.0, "r": 500.0,
            "fit": {"rms_px": 0.2, "inlier_frac": 1.0, "radius_fixed": False}}
    spin.setValue(6.00)                               # the outgoing slide's own entry
    SessionMixin._restore_slide_wells(pf, {"A1": prev})
    SessionMixin._restore_slide_regions(pf, {"A1": [300, 300, 1000, 1000]})
    assert pf._state["image_um_per_px"] == pytest.approx(6.0), "control: that slide had a scale of its own"
    # The incoming session: its own bright field is loaded first, and a file with no scale leaves none
    # (targeting_display._apply_bf_loaded assigns it unconditionally).
    pf._state["image_um_per_px"] = None
    pf._state["image_um_per_px_source"] = None
    reopened = MagicMock()
    reopened._state = pf._state                       # the same AppState the panel writes into
    reopened._slide_wells_diameter_mm = spin
    SessionMixin._restore_params(reopened, {}, json.loads('{"well_diameter_mm": 3.0}'), [], "p")
    assert spin.value() == pytest.approx(3.00)
    assert pf._state.get("image_um_per_px") is None, \
        "the entry was restored against the outgoing slide's outlines and scaled this slide by them"
    assert isinstance(pf._state, _app_state.AppState)  # a routed key set to None, never popped


def test_the_well_scale_decision_keeps_provenance_out_of_the_panel(_app):
    """The pure half, probed with DISTINCT values so a swapped argument cannot round-trip: 6 mm over a
    3,000 px RADIUS is 1.0 µm/px, and reading the radius as the diameter would give 2.0."""
    assert tsr.well_scale_decision(6.0, 3000.0) == (pytest.approx(1.0), True)
    assert tsr.well_scale_decision(6.0, 3000.0, standing=0.755, standing_source="objective") \
        == (pytest.approx(1.0), True)
    assert tsr.well_scale_decision(6.0, 3000.0, standing=0.4048,
                                   standing_source="image_metadata") == (pytest.approx(1.0), False)
    # Nothing measured, nothing derived — and a well size of zero is not a scale of infinity.
    assert tsr.well_scale_decision(6.0, None) == (None, False)
    assert tsr.well_scale_decision(0.0, 3000.0) == (None, False)
