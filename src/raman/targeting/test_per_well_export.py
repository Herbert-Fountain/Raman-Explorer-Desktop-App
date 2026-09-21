"""Exporting a WITec point list WELL BY WELL, off a multi-coverslip slide.

Two failures live here, and both are invisible while a single well is open.

**The output path is inherited.** ``_state`` and every widget in the Targeting window survive a
session open — one window is reused for the whole run. The Output CSV line edit was restored only
``if manifest.get("output_csv")``, and a well bundle written by ``slide_bundle.write_well_bundle``
records that field as ``""``. So opening A2 after exporting A1 left A1's path in the box, and A2's
export overwrote A1's file: same CSV, same ``.manifest.json``, no warning. Take the per-well route
across an 18-well slide and the day ends with one point list where eighteen were needed, the
seventeen lost ones being the ones already collected. This is the widget-level twin of the
cross-session ``_state`` carryover class that ``test_session_carryover`` and
``src/test_no_conditional_state_restore.py`` pin — that guard reads ``self._state[...]`` writes, so
a restore into a WIDGET is outside what it can see, and this file is the behavioural counterpart.

**The frame a pixel was clicked in.** A well cut from a slide stores its landmark pixels in its OWN
frame (``capture_split.write_slide_wells`` shifts them by the crop origin) while their stage
coordinates stay the slide's. The cells beside them are region-local too. The constant origin is
absorbed by the pixel->stage fit's TRANSLATION, so re-adding it anywhere on the export path — a
"helpful" reprojection into parent pixels before ``apply_similarity`` — shifts every target by the
crop origin while the fit RMS, the leave-one-out gate and the hull clip all stay perfectly green.
Measured on the real 18-well slide: 0.95 mm for the first well, 43.7 mm for the last, at RMS 0.000
µm (notebook entry 2026-09-17, the frame-offset fix). ``test_crop_frame_interlock`` covers the
refusal when the two frames DISAGREE; this covers the positive invariant, that a well whose origin
is not (0, 0) exports the stage coordinate its pixel really maps to.
"""
import csv
import os

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QLineEdit

from raman.targeting.pointlist_export import default_point_list_path
from raman.targeting.targeting_session import SessionMixin


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# --------------------------------------------------------------------------- #
# 1. the Output CSV path is per well, never inherited from the previous one    #
# --------------------------------------------------------------------------- #

def _params_ns(resident_path):
    """A TargetingWindow stand-in carrying a REAL line edit holding the PREVIOUS well's path.

    Everything else ``_restore_params`` touches is a MagicMock, because none of it can decide what
    the Output CSV box says. ``_state`` is a real :class:`AppState` for the same reason the sibling
    carryover tests use one: routed keys behave differently from a plain dict.
    """
    from unittest.mock import MagicMock
    from raman.core.app_state import AppState
    ns = MagicMock()
    ns._state = AppState()
    ns._out_csv_edit = QLineEdit()
    ns._out_csv_edit.setText(resident_path)
    return ns


#: Well A1's export, still sitting in the box when well A2 is opened. Distinct from A2's in the
#: well id, the only part of the two paths that differs — a restore that binds the wrong one cannot
#: masquerade as the right one.
_A1_CSV = os.path.join("C:", os.sep, "exp", "wells", "A1_point_list.csv")
_A2_ZIP = os.path.join("C:", os.sep, "exp", "wells", "A2.zip")
_A2_CSV = os.path.join("C:", os.sep, "exp", "wells", "A2_point_list.csv")


def test_a_well_whose_bundle_names_no_point_list_does_not_inherit_the_previous_wells_path(_app):
    ns = _params_ns(_A1_CSV)
    # Exactly what slide_bundle.build_well_bundle_manifest writes for every well it cuts.
    SessionMixin._restore_params(ns, {}, {"output_csv": ""}, [], _A2_ZIP)
    assert ns._out_csv_edit.text() == _A2_CSV, (
        "well A2 opened with well A1's Output CSV still in the box — its export would overwrite "
        f"A1's point list and manifest; box reads {ns._out_csv_edit.text()!r}")


def test_a_bundle_that_does_name_a_point_list_still_wins(_app):
    """The control: the per-well default must not be indiscriminate. An operator who chose a path,
    and whose session recorded it, gets that path back."""
    chosen = os.path.join("D:", os.sep, "runs", "monday.csv")
    ns = _params_ns(_A1_CSV)
    SessionMixin._restore_params(ns, {}, {"output_csv": chosen}, [], _A2_ZIP)
    assert ns._out_csv_edit.text() == chosen


def test_a_session_with_no_path_on_disk_clears_the_box_rather_than_inheriting(_app):
    """A session that was never written to disk has no per-well default to offer. Clearing shows the
    placeholder, which is a path the operator must look at; keeping A1's is a silent overwrite."""
    ns = _params_ns(_A1_CSV)
    SessionMixin._restore_params(ns, {}, {"output_csv": ""}, [], "")
    assert ns._out_csv_edit.text() == ""


def test_default_point_list_path_names_the_well_and_sits_beside_its_bundle():
    assert default_point_list_path(_A2_ZIP) == _A2_CSV
    assert default_point_list_path("") == ""
    assert default_point_list_path(None) == ""


def test_two_wells_of_one_slide_never_get_the_same_default_path():
    """The property that matters, stated directly: distinct bundles → distinct point lists."""
    paths = {default_point_list_path(os.path.join("C:", os.sep, "exp", "wells", f"{w}.zip"))
             for w in ("A1", "A2", "B3", "C6")}
    assert len(paths) == 4


# --------------------------------------------------------------------------- #
# 2. a target's stage coordinate comes from the frame its pixel was clicked in #
# --------------------------------------------------------------------------- #

# The slide's true pixel->stage map, in PARENT (full-slide) pixels. Deliberately distinct in every
# term — anisotropic would not be a similarity, but the scale, the two translations and the crop
# origin's two components are all different numbers, so a term substituted for another shows up.
_SCALE = 0.93                      # µm/px, the measured value for the 18-well PDMS slide
_TX, _TY = 4100.0, -2700.0         # stage origin: different sign, different magnitude
_ORIGIN = (7250.0, 13400.0)        # this well's crop origin in the slide — not (0, 0), ox != oy


def _stage_of_parent(px, py):
    return (_SCALE * px + _TX, _SCALE * py + _TY)


def _well_state():
    """One well as ``write_slide_wells`` leaves it: cells and landmark PIXELS in the well's own
    frame, landmark STAGE coordinates the slide's own."""
    ox, oy = _ORIGIN
    # An asymmetric quad in WELL pixels, so the fit is unique (no flip tie).
    well_px = [(120.0, 90.0), (1580.0, 140.0), (1490.0, 1620.0), (95.0, 1530.0)]
    landmarks = [{"label": f"L{i}", "pixel": [px, py],
                  "stage": list(_stage_of_parent(px + ox, py + oy)), "z": None}
                 for i, (px, py) in enumerate(well_px)]
    cells = [{"id": 11, "x": 400.0, "y": 300.0},
             {"id": 12, "x": 900.0, "y": 1100.0},
             {"id": 13, "x": 1300.0, "y": 700.0}]
    return {"bf_img": np.zeros((1700, 1700), dtype=np.uint8),
            "landmarks": landmarks, "mosaic_cells": cells,
            "crop_origin": ox and _ORIGIN, "fl": {"gates": {}}}


def test_a_cropped_wells_targets_are_exported_in_the_frame_its_landmarks_were_clicked_in(tmp_path):
    """Drive the REAL ``_export_gated_targets`` on a well whose crop origin is (7250, 13400) and
    read the written CSV back. Every target must land on the stage coordinate its PARENT pixel maps
    to — the origin is in the fit's translation, so adding it again anywhere would double it."""
    from raman.targeting.test_export_unification import _StubWindow
    st = _well_state()
    out = os.path.join(str(tmp_path), "A2_point_list.csv")
    win = _StubWindow(st, out)
    msg = win._export_gated_targets()
    assert not msg.startswith("ERROR"), msg

    with open(out, newline="", encoding="latin-1") as f:
        got = {row[0]: (float(row[1]), float(row[2])) for row in csv.reader(f) if row}
    assert len(got) == 3, got
    ox, oy = _ORIGIN
    for c in st["mosaic_cells"]:
        want = _stage_of_parent(c["x"] + ox, c["y"] + oy)
        have = got[f"c{c['id']}_p0"]
        # The fit is least-squares over four exact landmarks, so agreement is to numerical noise.
        # 0.01 µm is ~1/100 of a pixel and ~1/500 of the export's own 5 µm accuracy gate; the
        # failure guarded is the crop origin itself, 6.7 mm and 12.5 mm on these numbers.
        assert have == pytest.approx(want, abs=0.01), (
            f"cell {c['id']} exported at {have}, but its pixel ({c['x']}, {c['y']}) in this well's "
            f"frame is parent pixel ({c['x'] + ox}, {c['y'] + oy}) = stage {want}. A target's stage "
            f"coordinate must come from the same frame its landmark pixels were clicked in.")


def test_the_fit_absorbs_the_crop_origin_rather_than_reporting_it_as_error(tmp_path):
    """The control that makes the test above meaningful: the shifted landmarks fit CLEANLY, which is
    exactly why a re-added origin cannot be caught by the RMS gate and has to be pinned by value."""
    from raman.imaging.landmark_fit import fit_pixel_to_stage
    st = _well_state()
    cal = fit_pixel_to_stage(
        np.array([lm["pixel"] for lm in st["landmarks"]], dtype=float),
        np.array([lm["stage"] for lm in st["landmarks"]], dtype=float),
        min_landmarks=3, source_size=st["bf_img"].shape, auto_flip=True)
    assert cal.rms_residual_um < 0.01
