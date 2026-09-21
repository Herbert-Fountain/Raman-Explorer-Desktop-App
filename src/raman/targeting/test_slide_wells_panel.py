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


def test_a_fixed_radius_says_check_this_fit_and_a_free_one_reports_its_numbers():
    verdict, why = tsr.fit_verdict({"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False})
    assert verdict == "fit good" and "16.8" in why and "99" in why
    verdict, why = tsr.fit_verdict({"rms_px": 41.2, "inlier_frac": 0.62, "radius_fixed": True})
    assert verdict == "check this fit" and "consensus" in why
    assert tsr.fit_verdict({})[0] == "check this fit", "no fit record is not a good fit"
    assert tsr.fit_verdict({"rms_px": None, "inlier_frac": None, "radius_fixed": False})[0] \
        == "check this fit", "a fit with no numbers cannot be called good"


def test_the_diameter_is_shown_in_mm_when_a_scale_is_known_and_in_pixels_when_it_is_not():
    assert tsr.diameter_text(3280.0, 0.933) == "6.12 mm"
    assert tsr.diameter_text(3280.0, None) == "6,560 px"
    assert tsr.diameter_text(3280.0, 0.0) == "6,560 px", "a zero scale is no scale, not a 0 mm well"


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


def _find_wells(app, monkeypatch, wells=None, expected=18):
    """Press Find Wells with the detector stubbed and the worker running inline.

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
    f, cov, host = _panel({"bf_img": np.zeros((300, 600), np.float32)})
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda _parent, msg: warned.append(msg))
    f._warned = warned
    monkeypatch.setattr(
        "raman.imaging.well_detection.find_wells",
        lambda image, **kw: [_as_well(w) for w in (wells if wells is not None else _WELLS)])
    monkeypatch.setattr(qt_worker, "_SYNC", True)      # the worker runs inline; no event loop needed
    f._slide_wells_expected.setValue(expected)
    f._slide_wells_shape_circles.setChecked(True)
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
    assert "6,598 px" in texts[0] and "fit good" in texts[0]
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
    """An experiment where A2 is already acquired — the state that dropped A2 from the combo."""
    def __init__(self, acquired=("A2",)):
        self._acq = set(acquired)

    def well_status_of(self, wid):
        return "acquired" if wid in self._acq else "planned"


def test_an_acquired_wells_row_keeps_its_own_well_in_the_combo(_app):
    """The bug: an acquired well is dropped from the combo, so restoring its row left the combo on
    "Choose a well" — and the very next sync deleted that well's region from state. The well the row
    ALREADY holds is always offered; every other acquired well still is not."""
    f, _cov, _host = _panel({"slide_regions": {"A2": (0, 0, 100, 100)}}, experiment=_Exp())
    roi = f._add_region_box(rect=(0.0, 0.0, 100.0, 100.0), well_id="A2")
    combo = f._slide_region_rows[-1][1]
    assert combo.currentData() == "A2", "the row must come back on the well it was saved with"
    assert combo.findData("A4") >= 0, "a well that is NOT acquired is still offered"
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
    fitted circles differ by construction (CV 0.83% measured), so that notice would be permanently on
    and permanently useless."""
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


def test_every_new_label_on_this_panel_follows_the_house_style(_app):
    """Buttons and group titles are Title Case (src/test_ui_titlecase.py scans the constructor
    literals); the form's own labels are spelled out with a capital first letter."""
    from test_ui_titlecase import _is_title_case
    f, _cov, _host = _panel()
    for text in ("Slide Wells", "Find Wells", "Add One More Well", "Place Boxes",
                 "Save Slide Wells"):
        assert _is_title_case(text), text
    for label in ("Shape", "Expected wells"):
        assert label[0].isupper() and label == label.strip()
    assert f._slide_wells_find_btn.toolTip(), "every new control says what it does"
    assert f._slide_wells_expected.toolTip()
