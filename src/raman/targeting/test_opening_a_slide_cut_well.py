"""Opening a well cut from a slide gives the operator THAT well: its settings, its image, no leftovers.

Three failures on the path Save Slide Wells -> open a well, each measured in the running app on the
2026-09-20 culture array (notebook entry 2026-09-21, "Opening a slide-cut well gives the operator that
well"):

1. **A focal-band plan outlived the well it was computed in.** ``_restore_display`` recomputed the plan
   only when the bundle said bands had been computed, with nothing clearing it otherwise, and a well cut
   from a slide never says so. Computing bands in A3 and opening B3 left A3's plan resident with band 0
   selected and Export enabled; one press wrote ``B3_point_list_band_00_...csv`` holding A3's 21 cells
   and none of B3's. The laser re-doses one well, never targets the other, and the spectra that come
   back merge into the wrong well with no warning.
2. **Every slide-cut well opened with the acquisition settings reset** to Points per cell 1, Blanks 0,
   Integration 0 s, Accumulations 1, Laser power 0 and Cells to collect per well 0, because
   ``build_well_bundle_manifest`` wrote those numbers into every well it cut. The per-well route
   therefore collected ONE spectrum per cell, at the raw centroid, instead of the five the operator set.
3. **An opened slide-cut well showed the WHOLE SLIDE as its bright field** while its cells and
   landmarks sat in the well's own frame, so the cells were drawn over the wrong part of the slide and
   every pixel reader (Remove Debris measured 833 objects on the wrong pixels) read the wrong region.

Three more, found by the review of that fix (notebook entry 2026-09-21, "Remove Debris inside an opened
well"):

4. **Remove Debris pressed inside an opened well disagreed with the slide** for the same cells: the well
   carried no circle (the darkness arm had no wall) and no measurement scale of its own.
5. **A well written before the settings were carried opened with the placeholders and said nothing.**
6. **Add Tiff File kept the focal-band plan** of the image before, with its band selected.

Driven end to end through the REAL objects: a real ``TargetingWindow`` built offscreen, the real
experiment controller's Save Slide Wells and Open Well (``swap_active`` + ``WellSwapDriver``, with only
the Explore window stood in), the real session reader and restore pipeline, and the real Export button.
The well opened is B2, whose crop origin (71, 47) is not (0, 0) and not symmetric, and the settings are
distinct, non-default numbers (7 points, 13 blanks, 2.5 s ...), so a value bound to the wrong source
cannot pass for the right one. Every test states its CONTROL first: the condition the fix must change
is shown to hold before the well is opened, so a green result cannot come from a harness that never
reached the bug.
"""
import csv
import json
import os
import types
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication, QWidget

from raman.targeting import targeting_window as _tw_mod

_PARENT_HW = (96, 150)                        # (H, W) of the whole slide
#: Two wells, (x, y, w, h) in slide pixels. B2 is the one opened: its origin is neither (0, 0) nor
#: symmetric, so a window cut at the wrong origin, or with x and y swapped, lands on other pixels.
_ROIS = {"A1": (8, 6, 60, 40), "B2": (71, 47, 64, 44)}
_CELL_IDS = {"A1": (1, 2, 3, 4, 5, 6), "B2": (101, 102, 103, 104, 105, 106)}

#: What the operator set on the slide before pressing Save Slide Wells — none of them a widget default.
_SLIDE_SETTINGS = {"points_per_cell": 7, "blanks": 13, "acq_integration_s": 2.5, "acq_accumulations": 3,
                   "laser_power_mw": 40.0, "max_cells_per_well": 11, "acq_objective": "20×"}
#: What the window holds when B2 is opened: another well's numbers, distinct from the slide's in every
#: field, so an unrestored field shows up as a mismatch rather than as a coincidence.
_OTHER_SETTINGS = {"points_per_cell": 4, "blanks": 6, "acq_integration_s": 0.5, "acq_accumulations": 2,
                   "laser_power_mw": 22.0, "max_cells_per_well": 9, "acq_objective": "50×"}
_WIDGETS = {"points_per_cell": "_pts_per_cell_spin", "blanks": "_blank_spin",
            "acq_integration_s": "_integration_spin", "acq_accumulations": "_accum_spin",
            "laser_power_mw": "_laser_power_spin", "max_cells_per_well": "_max_per_well_spin",
            "acq_objective": "_acq_obj_combo"}


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _DropWidget(QWidget):
    def __init__(self, *a, **k):
        super().__init__()


def _real_window():
    """The real Targeting Setup window, built offscreen with its panel (the same construction
    ``test_targeting_window`` uses)."""
    tw = _tw_mod.TargetingWindow(
        cfg={"paths": {"processed_dir": "processed", "raw_dir": "raw", "output_dir": "out"},
             "maps": [{"laser_nm": 532}]},
        root=Path("."), viewer=MagicMock(), qtimer=MagicMock(), drop_widget=_DropWidget,
        explore_source=MagicMock(), targeting_session_ops={}, targeting_setup_windows=[],
        targeting_shared={}, compute_results_snapshot=MagicMock(return_value=None),
        results_embcache_path=lambda: Path("no_such_emb.npz"), results_snapshot_csv=MagicMock())
    tw.open()
    return tw


def _read_settings(tw):
    return {k: (getattr(tw, w).currentText() if k == "acq_objective" else getattr(tw, w).value())
            for k, w in _WIDGETS.items()}


def _set_settings(tw, values):
    for k, v in values.items():
        w = getattr(tw, _WIDGETS[k])
        w.setCurrentText(v) if k == "acq_objective" else w.setValue(v)


def _slide_pixels():
    """A bright ramp in which every background pixel is a distinct value (1000 + y * 151 + x), with
    each cell painted as a dark 9 x 9 square of its own grey level. A window cut anywhere else, or a
    cell read at the wrong place, lands on different numbers, and the ramp is a plane the debris
    rule's background fit reproduces exactly, so a darkness measured inside the well can be compared
    with the slide's to rounding."""
    y, x = np.mgrid[0:_PARENT_HW[0], 0:_PARENT_HW[1]]
    img = (1000 + y * 151 + x).astype(np.uint16)
    for c in _slide_cells():
        cx, cy = int(c["x"]), int(c["y"])
        img[cy - 4:cy + 5, cx - 4:cx + 5] = 300 + 40 * (c["id"] % 100)
    return img


def _slide_cells():
    """Six 8 x 8 px square cells inside each well, in SLIDE pixels."""
    cells = []
    for wid, (x0, y0, _w, _h) in _ROIS.items():
        for k, cid in enumerate(_CELL_IDS[wid]):
            cx, cy = float(x0 + 10 + 16 * (k % 3)), float(y0 + 10 + 16 * (k // 3))
            cells.append({"id": cid, "x": cx, "y": cy, "area_px": 64,
                          "outline": [[cx - 4, cy - 4], [cx + 4, cy - 4], [cx + 4, cy + 4],
                                      [cx - 4, cy + 4]]})
    return cells


def _slide_landmarks(tol_um):
    """Six landmarks spanning the slide: stage = 0.93 * pixel + (4100, -2700) µm, and a focus Z tilted
    in x by ~2.5 band widths across the slide, so Compute Bands finds several bands."""
    h, w = _PARENT_HW
    k = (2.5 * 2 * tol_um) / w
    pts = [(3, 3), (w - 4, 4), (4, h - 4), (w - 5, h - 5), (w / 2, 3), (w / 2, h - 4)]
    return [{"label": f"L{i + 1}", "pixel": [float(x), float(y)],
             "stage": [4100.0 + 0.93 * x, -2700.0 + 0.93 * y], "z": 100.0 + k * x}
            for i, (x, y) in enumerate(pts)]


@pytest.fixture
def slide(_app, tmp_path, monkeypatch):
    """A slide loaded in the REAL window, cut into A1 and B2 by the REAL Save Slide Wells, with the
    operator's acquisition settings set before the press. Returns a namespace of the live objects."""
    from raman.app import dialogs
    from raman.app import napari_explorer as ne
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(a[1] if len(a) > 1 else a))
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    tw = _real_window()
    path = tmp_path / "slide_BF.tif"
    parent = _slide_pixels()
    tifffile.imwrite(str(path), parent)
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    st = tw._state
    st["slide_regions"] = {w: tuple(float(v) for v in r) for w, r in _ROIS.items()}
    st["mosaic_cells"] = _slide_cells()
    st["landmarks"] = _slide_landmarks(float(tw._band_tol_spin.value()))
    st["um_per_px"] = 0.93
    _set_settings(tw, _SLIDE_SETTINGS)
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "E.rexp"), name="E")
    report = ctrl.save_slide_wells()
    assert report is not None and not warned, warned
    assert report["by_well"] == {"A1": 6, "B2": 6}, report
    return types.SimpleNamespace(tw=tw, ctrl=ctrl, parent=parent, warned=warned, tmp=tmp_path,
                                 exp=ctrl.get_experiment())


def _open(slide, well):
    from raman.app.gui_flows import MessageBoxDriver
    with MessageBoxDriver(answer_yes=True):
        slide.ctrl.on_open_well(well)
    assert slide.exp.active_well_id == well, f"well {well} did not open"


# --------------------------------------------------------------------------------------------------
# 2. the slide's acquisition settings travel into every well cut from it
# --------------------------------------------------------------------------------------------------

def test_an_opened_slide_cut_well_carries_the_slides_acquisition_settings(slide):
    tw = slide.tw
    _set_settings(tw, _OTHER_SETTINGS)
    assert _read_settings(tw) == _OTHER_SETTINGS, "control: the window must hold other numbers first"
    _open(slide, "B2")
    got = _read_settings(tw)
    assert got == _SLIDE_SETTINGS, (
        "well B2 did not open with the acquisition settings its slide had when Save Slide Wells was "
        f"pressed: {got}")


def test_the_bundle_itself_records_the_slides_settings(slide):
    with zipfile.ZipFile(slide.exp.well("B2").bundle_path) as zf:
        man = json.loads(zf.read("manifest.json"))
    assert {k: man[k] for k in _SLIDE_SETTINGS} == _SLIDE_SETTINGS


def test_a_value_saved_inside_a_well_still_wins_on_reopen(slide, monkeypatch):
    """File > Save inside a well records that well's own numbers, and they come back on reopen — the
    slide's settings are where a well STARTS, not a value that overrides the operator's."""
    from raman.core import qt_worker
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    tw = slide.tw
    _open(slide, "B2")
    assert _read_settings(tw) == _SLIDE_SETTINGS, "control: B2 opens with the slide's settings"
    _set_settings(tw, _OTHER_SETTINGS)
    tw._save_session()
    _open(slide, "A1")
    assert _read_settings(tw) == _SLIDE_SETTINGS, "control: A1 still opens with the slide's settings"
    _open(slide, "B2")
    got = _read_settings(tw)
    assert got == _OTHER_SETTINGS, f"the settings saved inside B2 were lost on reopen: {got}"


# --------------------------------------------------------------------------------------------------
# 3. the bright field shown and read is the well's own window of the capture
# --------------------------------------------------------------------------------------------------

def test_an_opened_slide_cut_well_holds_its_own_window_of_the_slide(slide):
    tw = slide.tw
    x, y, w, h = _ROIS["B2"]
    assert tw._state["bf_img"].shape == _PARENT_HW, "control: the slide is what is loaded before"
    _open(slide, "B2")
    bf = tw._state["bf_img"]
    assert bf.shape == (h, w), f"well B2 opened holding a {bf.shape} image, not its {h}x{w} window"
    assert np.array_equal(bf, slide.parent[y:y + h, x:x + w].astype(bf.dtype)), (
        "well B2's bright field is not the slide's pixels at B2's origin")
    for c in tw._state["mosaic_cells"]:
        cx, cy = int(round(c["x"])), int(round(c["y"]))
        assert bf[cy, cx] == slide.parent[cy + y, cx + x], (
            f"cell {c['id']} sits on a pixel that is not the one it was segmented on")


def test_the_drawn_bright_field_is_the_wells_window(slide):
    """Guard the RENDERED state, not only the state dict: the image item keeps whatever it was last
    given, so the picture could stay the slide while the state says the well."""
    from raman.app.gui_flows import item_rect, overview_matches_plane
    tw = slide.tw
    _open(slide, "B2")
    x, y, w, h = _ROIS["B2"]
    assert tuple(round(v) for v in item_rect(tw._bf_item)) == (0, 0, w, h)
    img = tw._bf_item.image
    ds = tw._state.get("bf_overview_ds") or 1
    assert overview_matches_plane(img, slide.parent[y:y + h, x:x + w].astype(np.float32), ds), (
        "the bright field drawn for well B2 is not B2's window of the slide")


def test_remove_debris_inside_the_well_measures_what_the_slide_measured(slide):
    """The debris rule's per-object darkness, measured inside the opened well, against the same objects
    measured on the whole slide. Its size arm is set to name EVERY object, so every object's metrics
    come back; the rule's thresholds are not what is under test here, the pixels it reads are."""
    from raman.imaging import debris_filter as dbf
    tw = slide.tw
    kw = dict(remove_dark=False, min_area_px=10 ** 6, um_per_px=0.93)
    on_slide = dbf.classify_cells(_slide_cells(), slide.parent, **kw)["verdicts"]
    want = {cid: on_slide[cid] for cid in _CELL_IDS["B2"]}
    assert all(v["p05_d"] < 0.5 for v in want.values()), (
        f"control: on the slide every B2 cell measures dark ({want})")
    _open(slide, "B2")
    snap = [{k: c.get(k) for k in ("id", "x", "y", "area_px", "outline")}
            for c in tw._state["mosaic_cells"]]
    got = dbf.classify_cells(snap, tw._state["bf_img"], **kw)["verdicts"]
    assert set(got) == set(_CELL_IDS["B2"]), sorted(got)
    for cid in _CELL_IDS["B2"]:
        for metric in ("area_px", "p05_d", "dark_frac_d"):
            assert got[cid][metric] == pytest.approx(want[cid][metric], rel=1e-6), (
                f"cell {cid}: {metric} {got[cid][metric]} inside the opened well, "
                f"{want[cid][metric]} on the slide — the well's pixels are not the slide's")


# --------------------------------------------------------------------------------------------------
# 1. no band plan, and no selected band, survives into another well
# --------------------------------------------------------------------------------------------------

def _written_cell_ids(path):
    from raman.session.pointlist_results import parse_point_name
    with open(path, newline="", encoding="utf-8") as fh:
        names = [row[0] for row in csv.reader(fh) if row]
    return {parse_point_name(n).cell_id for n in names if parse_point_name(n).kind == "cell"}


def test_opening_a_well_leaves_no_band_plan_from_the_well_before(slide):
    from raman.app.gui_flows import MessageBoxDriver
    tw = slide.tw
    _open(slide, "A1")
    with MessageBoxDriver(answer_yes=True):
        tw._on_compute_bands()
        tw._chk_show_bands.setChecked(True)            # the bands drawn on A1's image
    plan = tw._state.get("band_plan")
    assert plan is not None and plan["band_cells"], (
        f"control: Compute Bands must produce a plan in A1 ({tw._lbl_fb_status.text()})")
    tw._export_cells_combo.setCurrentIndex(1)         # "Only the selected focal band" (2026-10-20)
    tw._select_band(sorted(plan["band_cells"])[0])
    a1_status = tw._lbl_fb_status.text()
    assert tw._state.get("selected_band") is not None and tw._band_list.count() > 0, "control"
    assert tw._export_preview_lbl.text().startswith("Scope: band"), "control: A1 exports a band"
    assert "band" in a1_status and tw._lbl_focus_accuracy.text(), "control: A1's band words are shown"
    assert tw._band_overlay_item.isVisible(), "control: A1's bands are drawn"
    _open(slide, "B2")
    assert tw._state.get("band_plan") is None, "A1's focal-band plan is still resident in B2"
    assert tw._state.get("selected_band") is None, "A1's selected band is still selected in B2"
    assert tw._state.get("band_field") is None and tw._state.get("band_fill_rgba") is None, (
        "A1's band picture is still cached in B2")
    # What the operator READS, not only the state: the list, the export scope and the two band lines.
    assert tw._band_list.count() == 0, "B2's band list still shows A1's bands"
    assert tw._export_preview_lbl.text().startswith("Scope: all gated cells"), (
        f"B2's export preview still describes a band: {tw._export_preview_lbl.text()!r}")
    assert tw._lbl_fb_status.text() != a1_status and "Compute Bands" in tw._lbl_fb_status.text(), (
        f"B2's band status still reads A1's: {tw._lbl_fb_status.text()!r}")
    assert tw._lbl_focus_accuracy.text() == "", (
        f"B2 still shows A1's focus-surface readout: {tw._lbl_focus_accuracy.text()!r}")
    # Ticking "Show bands on image" in B2, which has no bands, must draw nothing — not A1's picture.
    with MessageBoxDriver(answer_yes=True):
        tw._chk_show_bands.setChecked(True)
    assert not tw._band_overlay_item.isVisible(), "B2 draws A1's focal bands over its own image"


def _display_ns():
    """A window stand-in whose ``_state`` is a REAL AppState holding another well's band plan."""
    from raman.core.app_state import AppState
    ns = MagicMock()
    ns._state = AppState()
    for k, v in (("band_plan", {"band_cells": {0: [1, 2]}}), ("_band_plan_sig", (1.0, 2.0, 3)),
                 ("selected_band", 0), ("band_field", {"idx": []}), ("band_fill_rgba", "A1's fill")):
        ns._state[k] = v
    return ns


def test_a_malformed_display_block_cannot_keep_the_previous_wells_band_plan(_app):
    """The clear sits ABOVE the focal-band restore's try: a tolerance that does not parse makes that
    block raise and be skipped, and the other well's plan must not survive because of it."""
    from raman.targeting.targeting_session import SessionMixin
    ns = _display_ns()
    SessionMixin._restore_display(ns, {}, {"display": {"focal_band_tolerance_um": "junk"}}, [], "B2.zip")
    for k in ("band_plan", "_band_plan_sig", "selected_band", "band_field", "band_fill_rgba"):
        assert ns._state.get(k) is None, f"{k} from the previous well survived a malformed display block"


def test_a_session_that_did_compute_bands_still_recomputes_them_on_open(_app):
    """The control for the clear: it must not stop a session's OWN bands coming back."""
    from raman.targeting.targeting_session import SessionMixin
    ns = _display_ns()
    ns._compute_band_plan.return_value = (True, "2 bands")
    SessionMixin._restore_display(ns, {}, {"display": {"focal_bands_computed": True}}, [], "B2.zip")
    ns._compute_band_plan.assert_called_once()
    ns._lbl_fb_status.setText.assert_called_with("2 bands")


def test_one_press_of_export_in_the_opened_well_writes_that_wells_cells(slide, monkeypatch):
    """The consequence that matters: whatever the operator did in the well before, Export in B2 writes
    B2's cells, under B2's name, and none of A1's — and the one file handed to WITec is B2's, in the
    experiment's For WITec folder, shown selected (2026-10-20)."""
    from raman.app.gui_flows import DialogRecorder, MessageBoxDriver
    from raman.targeting import targeting_common
    revealed = []
    monkeypatch.setattr(targeting_common, "reveal_in_file_manager", lambda p: revealed.append(str(p)))
    tw = slide.tw
    _open(slide, "A1")
    with MessageBoxDriver(answer_yes=True):
        tw._on_compute_bands()
    plan = tw._state.get("band_plan")
    assert plan is not None and plan["band_cells"], "control: A1 has bands"
    tw._select_band(sorted(plan["band_cells"])[0])
    _open(slide, "B2")
    wells_dir = Path(slide.exp.folder) / "wells"
    before = set(os.listdir(wells_dir))
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        tw._export_btn.click()
    written = sorted(wells_dir / n for n in set(os.listdir(wells_dir)) - before if n.endswith(".csv"))
    assert written, f"Export in B2 wrote no point list ({tw._export_preview_lbl.text()!r})"
    for f in written:
        assert f.name.startswith("B2_"), f"Export in B2 wrote {f.name}"
        ids = _written_cell_ids(f)
        assert ids and ids <= set(_CELL_IDS["B2"]), (
            f"{f.name} holds cells {sorted(ids)} — B2's are {list(_CELL_IDS['B2'])}")
    witec = Path(slide.exp.folder) / "For WITec"
    assert sorted(n for n in os.listdir(witec) if (witec / n).is_file()) == ["B2_point_list.csv"]
    assert revealed == [str(witec / "B2_point_list.csv")], revealed


# --------------------------------------------------------------------------------------------------
# 4. Remove Debris pressed INSIDE an opened well gives the slide's verdicts for the same cells
# --------------------------------------------------------------------------------------------------
#
# The well carries its own circle (moved into its own frame) and the slide's MEASUREMENT scale, so the
# debris rule's darkness arm has a wall to measure from and its 450 µm² cutoff is converted at the scale
# the slide used. Measured 2026-09-21 before this: the opened well had no circle and no scale of its own,
# the darkness arm judged nothing, and the cutoff was converted at another scale (real A5: 2 excluded in
# the well, 166 on the slide).

_WS_HW = (700, 1300)                  # (H, W) of a slide big enough for the rule's 200 px wall margin
#: Two circular wells, slide pixels. B2's box origin (655, 45) is neither (0, 0) nor symmetric.
_WS_CIRCLES = {"A1": (320.0, 350.0, 290.0), "B2": (955.0, 345.0, 300.0)}
_WS_SCALE = (0.8, "well_geometry")    # the slide's measurement scale: 450 µm² -> 704 px²
#: Per well: (id offset, dx, dy, side px, kind), relative to the well's centre. "dark" is painted at a
#: fixed grey far below the background, "faint" at 95% of it.
#:   +1 dark, 30 px, at the centre       -> DARK on the slide (needs the wall: 300 px inside it)
#:   +2 faint, 30 px                     -> kept
#:   +3 faint, 20 px = 400 px²           -> SMALL at any scale near 0.8 µm/px
#:   +4 dark, 30 px, 70 px from the wall -> kept (inside the wall margin: darkness not trusted there)
#:   +5 faint, 26 px = 676 px²           -> SMALL at 0.8 µm/px (704 px²), kept at 0.93 (521 px²)
_WS_LAYOUT = ((1, 0, 0, 30, "dark"), (2, 50, 0, 30, "faint"), (3, -50, 0, 20, "faint"),
              (4, None, 0, 30, "dark"), (5, 0, 50, 26, "faint"))
_WS_IDS = {"A1": 100, "B2": 200}


def _ws_cells():
    cells = []
    for wid, (cx, cy, r) in _WS_CIRCLES.items():
        for k, dx, dy, side, kind in _WS_LAYOUT:
            dx = (r - 70.0) if dx is None else dx
            x, y, h = cx + dx, cy + dy, side / 2.0
            cells.append({"id": _WS_IDS[wid] + k, "x": x, "y": y, "area_px": side * side, "kind": kind,
                          "outline": [[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h]]})
    return cells


def _ws_pixels():
    y, x = np.mgrid[0:_WS_HW[0], 0:_WS_HW[1]]
    img = (1000 + 3 * y + x).astype(np.uint16)          # a plane: the rule's background fit is exact
    for c in _ws_cells():
        h = int(round(np.sqrt(c["area_px"]) / 2))
        ys, xs = slice(int(c["y"]) - h, int(c["y"]) + h), slice(int(c["x"]) - h, int(c["x"]) + h)
        img[ys, xs] = 300 if c["kind"] == "dark" else (img[ys, xs] * 0.95).astype(np.uint16)
    return img


def _ws_circle_record(cx, cy, r):
    return {"kind": "circle", "cx": cx, "cy": cy, "r": r, "detector": "test",
            "fit": {"rms_px": 0.5, "inlier_frac": 0.95, "ang_coverage": 0.9, "texture_cue_frac": None,
                    "radius_fixed": False}}


def _ws_box(cx, cy, r):
    return (cx - r, cy - r, 2 * r, 2 * r)


@pytest.fixture
def well_slide(_app, tmp_path, monkeypatch):
    """A slide of two CIRCULAR wells with a measurement scale and no landmark fit, loaded in the REAL
    window and cut into A1 and B2 by the REAL Save Slide Wells."""
    return _make_well_slide(tmp_path, monkeypatch, fit_um_per_px=None)


@pytest.fixture
def well_slide_fitted(_app, tmp_path, monkeypatch):
    """The same slide with landmarks fitted at 0.93 µm/px beside its 0.8 µm/px measurement scale."""
    return _make_well_slide(tmp_path, monkeypatch, fit_um_per_px=0.93)


def _ws_landmarks(upp):
    h, w = _WS_HW
    pts = [(10, 10), (w - 10, 12), (12, h - 10), (w - 12, h - 12), (w / 2, h / 2)]
    return [{"label": f"L{i + 1}", "pixel": [float(x), float(y)],
             "stage": [4100.0 + upp * x, -2700.0 + upp * y], "z": None} for i, (x, y) in enumerate(pts)]


def _make_well_slide(tmp_path, monkeypatch, *, fit_um_per_px):
    from raman.app import dialogs
    from raman.app import napari_explorer as ne
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(a[1] if len(a) > 1 else a))
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    tw = _real_window()
    path = tmp_path / "well_slide_BF.tif"
    parent = _ws_pixels()
    tifffile.imwrite(str(path), parent)
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    st = tw._state
    st["slide_regions"] = {w: _ws_box(*c) for w, c in _WS_CIRCLES.items()}
    st["slide_region_wells"] = {w: _ws_circle_record(*c) for w, c in _WS_CIRCLES.items()}
    st["mosaic_cells"] = [{k: v for k, v in c.items() if k != "kind"} for c in _ws_cells()]
    st["image_um_per_px"], st["image_um_per_px_source"] = _WS_SCALE
    if fit_um_per_px is None:
        assert st.get("um_per_px") is None and not any(
            lm.get("pixel") for lm in st.get("landmarks") or []), "control: no landmark fit"
    else:
        st["landmarks"] = _ws_landmarks(fit_um_per_px)
        tw._update_corner_ui()                     # what the landmark table does when stage XY is typed
        assert st.get("um_per_px") == pytest.approx(fit_um_per_px), "control: the slide is fitted"
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "W.rexp"), name="W")
    report = ctrl.save_slide_wells()
    assert report is not None and not warned, warned
    assert report["by_well"] == {"A1": 5, "B2": 5}, report
    return types.SimpleNamespace(tw=tw, ctrl=ctrl, parent=parent, path=path, warned=warned,
                                 tmp=tmp_path, exp=ctrl.get_experiment())


def _press_remove_debris(tw):
    """Press Remove Debris the way the operator does and wait for the pass to report. Returns the
    debris-excluded cells ``{id: cell}`` and what the press logged."""
    from raman.app.gui_flows import DialogRecorder, MessageBoxDriver, click, log_text, text_added
    from raman.core.qt_wait import wait_for
    before = log_text(tw)
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        click(tw._central, "Remove Debris")
        done = wait_for(lambda: "object(s) as debris" in text_added(before, log_text(tw))
                        or "Remove debris:" in text_added(before, log_text(tw)), timeout_s=120)
    said = text_added(before, log_text(tw))
    assert done, f"Remove Debris never reported: {said!r}"
    return ({int(c["id"]): c for c in tw._state["mosaic_cells"] if c.get("excl_reason") == "debris"},
            said)


def test_an_opened_well_holds_its_own_circle_and_the_slides_scale_never_as_a_fit(well_slide):
    from raman.imaging.image_scale import measurement_scale
    tw = well_slide.tw
    tw._state["image_um_per_px"], tw._state["image_um_per_px_source"] = 0.5, "objective"
    assert measurement_scale(tw._state) == (0.5, "objective"), "control: the window holds another scale"
    _open(well_slide, "B2")
    cx, cy, r = _WS_CIRCLES["B2"]
    ox, oy = _ws_box(cx, cy, r)[:2]
    wells = tw._state.get("slide_region_wells") or {}
    assert set(wells) == {"B2"}, f"B2 opened with the circles {sorted(wells)}"
    assert (wells["B2"]["cx"], wells["B2"]["cy"], wells["B2"]["r"]) == (cx - ox, cy - oy, r), wells["B2"]
    assert measurement_scale(tw._state) == _WS_SCALE, measurement_scale(tw._state)
    assert tw._state.get("um_per_px") is None, "the slide's measurement scale became a registration"


def test_remove_debris_pressed_in_the_opened_well_gives_the_slides_verdicts(well_slide):
    tw = well_slide.tw
    b2 = {_WS_IDS["B2"] + k for k, *_ in _WS_LAYOUT}
    on_slide, _said = _press_remove_debris(tw)
    want = {cid: c for cid, c in on_slide.items() if cid in b2}
    # CONTROL: on the slide the darkness arm acted (it needs the wall) and the 676 px² object was small
    # (it needs 0.8 µm/px), so a well without its circle, or at another scale, cannot give these.
    assert set(want) == {201, 203, 205}, sorted(want)
    assert want[201]["debris_metrics"]["p05_d"] < 0.7 and want[201]["debris_metrics"]["area_px"] >= 704
    _open(well_slide, "B2")
    got, said = _press_remove_debris(tw)
    assert set(got) == set(want), (
        f"inside B2 Remove Debris excluded {sorted(got)}, the slide {sorted(want)}; it said {said!r}")
    for cid, c in want.items():
        for metric in ("area_px", "p05_d", "dark_frac_d", "d_wall_px"):
            assert got[cid]["debris_metrics"][metric] == pytest.approx(
                c["debris_metrics"][metric], rel=1e-6), (cid, metric)
    for key in ("min_area_px", "large_area_px", "um_per_px", "um_per_px_source"):
        assert got[201]["debris_policy"][key] == want[201]["debris_policy"][key], key
    assert "could not be judged on darkness" not in said, said


def test_with_a_landmark_fit_the_fit_governs_on_the_slide_and_in_the_well(well_slide_fitted):
    """measurement_scale prefers the landmark fit, on the slide and in the well alike: the carried image
    scale is the well's scale only where no fit exists, and never becomes one."""
    tw = well_slide_fitted.tw
    b2 = {_WS_IDS["B2"] + k for k, *_ in _WS_LAYOUT}
    on_slide, _said = _press_remove_debris(tw)
    want = {cid: c for cid, c in on_slide.items() if cid in b2}
    # CONTROL: at the 0.93 µm/px fit the 676 px² object is kept (521 px² cutoff); at the 0.8 µm/px
    # image scale it would be small, so this set tells the two scales apart.
    assert set(want) == {201, 203}, sorted(want)
    _open(well_slide_fitted, "B2")
    got, said = _press_remove_debris(tw)
    assert set(got) == set(want), f"inside B2: {sorted(got)}, on the slide: {sorted(want)}; {said!r}"
    assert got[201]["debris_policy"]["um_per_px"] == pytest.approx(0.93)
    assert got[201]["debris_policy"]["um_per_px_source"] == want[201]["debris_policy"]["um_per_px_source"]


def test_a_cut_well_without_its_circle_sends_the_operator_back_to_the_slide(well_slide):
    """A well written before the circle was carried has no wall to measure darkness from. Inside a
    one-well crop "Detect the well circles" points at Find Wells; the circle belongs to the slide."""
    tw = well_slide.tw
    _rewrite_manifest(well_slide.exp.well("B2").bundle_path, slide_region_wells=None)
    _open(well_slide, "B2")
    assert not tw._state.get("slide_region_wells"), "control: B2 opened with no circle"
    got, said = _press_remove_debris(tw)
    assert 201 not in got, "control: with no wall the darkness arm cannot act"
    assert "could not be judged on darkness" in said, said
    assert "Save Slide Wells again" in said and "Detect the well circles" not in said, said


def test_file_save_inside_the_well_keeps_its_circle_and_scale_on_reopen(well_slide, monkeypatch):
    from raman.core import qt_worker
    from raman.imaging.image_scale import measurement_scale
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    tw = well_slide.tw
    _open(well_slide, "B2")
    circle = dict(tw._state["slide_region_wells"]["B2"])
    assert measurement_scale(tw._state) == _WS_SCALE, "control: B2 opens with the slide's scale"
    tw._save_session()
    _open(well_slide, "A1")
    assert set(tw._state["slide_region_wells"]) == {"A1"}, "control: A1 opens with its own circle"
    _open(well_slide, "B2")
    assert measurement_scale(tw._state) == _WS_SCALE, (
        f"B2 lost the slide's scale on a File > Save: {measurement_scale(tw._state)}")
    assert tw._state["slide_region_wells"] == {"B2": circle}


# --------------------------------------------------------------------------------------------------
# 5. a well saved BEFORE the slide's settings were carried says so when it is opened
# --------------------------------------------------------------------------------------------------

#: What Save Slide Wells wrote into every well before 2026-09-21. acq_objective "" is the tell: the
#: non-editable 20×/50× combo can never produce it.
_PLACEHOLDERS = {"blanks": 0, "points_per_cell": 1, "max_cells_per_well": 0, "laser_power_mw": 0.0,
                 "acq_objective": "", "acq_integration_s": 0.0, "acq_accumulations": 1}


def _rewrite_manifest(zip_path, **changes):
    with zipfile.ZipFile(zip_path) as zf:
        members = {i.filename: zf.read(i.filename) for i in zf.infolist()}
    man = json.loads(members["manifest.json"])
    man.update(changes)
    members["manifest.json"] = json.dumps(man).encode("utf-8")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def test_a_well_saved_with_placeholder_settings_says_so_and_what_to_do(slide):
    from raman.app.gui_flows import log_text, text_added
    tw = slide.tw
    _rewrite_manifest(slide.exp.well("B2").bundle_path, **_PLACEHOLDERS)
    before = log_text(tw)
    _open(slide, "A1")
    assert "placeholder" not in text_added(before, log_text(tw)), (
        "control: a well written with the slide's settings must not be flagged")
    before = log_text(tw)
    _open(slide, "B2")
    said = text_added(before, log_text(tw))
    assert _read_settings(tw)["points_per_cell"] == 1, "control: B2 opened with the placeholders"
    assert "placeholder" in said and "Save Slide Wells again" in said, said
    for words in ("Points per cell 1", "Blanks 0", "Integration 0 s", "Accumulations 1",
                  "Laser power 0 mW", "Cells to collect per well 0"):
        assert words in said, f"{words!r} not named in {said!r}"


# --------------------------------------------------------------------------------------------------
# 6. Add Tiff File leaves no band plan from the image before
# --------------------------------------------------------------------------------------------------

def test_add_tiff_file_leaves_no_band_plan_from_the_image_before(slide, monkeypatch):
    from raman.app import dialogs
    from raman.app.gui_flows import DialogRecorder, MessageBoxDriver, click
    from raman.core.qt_wait import wait_for
    tw = slide.tw
    _open(slide, "A1")
    with MessageBoxDriver(answer_yes=True):
        tw._on_compute_bands()
        tw._chk_show_bands.setChecked(True)
    plan = tw._state.get("band_plan")
    assert plan is not None and plan["band_cells"], "control: A1 has bands"
    tw._select_band(sorted(plan["band_cells"])[0])
    a1_status = tw._lbl_fb_status.text()
    assert tw._band_list.count() > 0 and tw._lbl_focus_accuracy.text(), "control: A1's bands are shown"
    assert tw._band_overlay_item.isVisible(), "control: A1's bands are drawn"
    # Add Tiff File, clicked: the slide's bright field over A1.
    monkeypatch.setattr(dialogs, "get_open_file", lambda *a, **k: str(slide.tmp / "slide_BF.tif"))
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        click(tw._central, "Add Tiff File")
        assert wait_for(lambda: not tw._state.get("_bf_loading")
                        and tw._state["bf_img"].shape == _PARENT_HW, timeout_s=60), "the slide never loaded"
    for k in ("band_plan", "_band_plan_sig", "selected_band", "band_field", "band_fill_rgba"):
        assert tw._state.get(k) is None, f"{k} from A1 survived Add Tiff File"
    assert tw._band_list.count() == 0, "the band list still shows A1's bands"
    assert tw._lbl_fb_status.text() != a1_status and "Compute Bands" in tw._lbl_fb_status.text()
    assert tw._lbl_focus_accuracy.text() == "", "A1's focus-surface readout is still shown"
    assert not tw._band_overlay_item.isVisible(), "A1's bands are still drawn over the slide"
    # The operator re-places the landmarks and re-segments: new cells, some under A1's ids.
    tw._state["mosaic_cells"] = _slide_cells()
    tw._state["landmarks"] = _slide_landmarks(float(tw._band_tol_spin.value()))
    tw._update_corner_ui()
    out = slide.tmp / "after" / "slide_after.csv"
    out.parent.mkdir()
    tw._out_csv_edit.setText(str(out))
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        tw._export_btn.click()
    written = sorted(p.name for p in out.parent.iterdir() if p.suffix == ".csv")
    assert written, f"control: Export wrote nothing ({tw._export_preview_lbl.text()!r})"
    assert not [n for n in written if "_band_" in n], f"Export wrote A1's band file: {written}"
