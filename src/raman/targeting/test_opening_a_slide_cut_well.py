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
   Integration 0 s, Accumulations 1, Laser power 0 and Maximum cells per well 0, because
   ``build_well_bundle_manifest`` wrote those numbers into every well it cut. The per-well route
   therefore collected ONE spectrum per cell, at the raw centroid, instead of the five the operator set.
3. **An opened slide-cut well showed the WHOLE SLIDE as its bright field** while its cells and
   landmarks sat in the well's own frame, so the cells were drawn over the wrong part of the slide and
   every pixel reader (Remove Debris measured 833 objects on the wrong pixels) read the wrong region.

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


def test_one_press_of_export_in_the_opened_well_writes_that_wells_cells(slide):
    """The consequence that matters: whatever the operator did in the well before, Export in B2 writes
    B2's cells, under B2's name, and none of A1's."""
    from raman.app.gui_flows import DialogRecorder, MessageBoxDriver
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
