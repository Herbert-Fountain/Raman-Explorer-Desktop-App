"""Tests for slide_bundle — one coverslip's full, reopenable session bundle cut from a slide.

The bundle must reopen the way any well's bundle does: its members present, its bright-field shape the
CROP's (so the loader cuts the right window out of the embedded capture), its cells readable in the
well's own frame, and its calibration accepted ONLY when the slide's landmarks are present.
"""
import json
import zipfile

import numpy as np
import tifffile

from raman.session import slide_bundle as sb
from raman.session import view_repair as vr


def _capture_files(tmp_path):
    bf = tmp_path / "cap_BF.tif"
    fl = tmp_path / "cap_FL.tif"
    tifffile.imwrite(str(bf), np.zeros((200, 300), np.uint16))
    tifffile.imwrite(str(fl), np.zeros((200, 300, 3), np.uint16))
    return str(bf), str(fl)


_LMS = [{"label": "L1", "pixel": [10.0, 10.0], "stage": [1.0, 2.0], "z": None},
        {"label": "L2", "pixel": [90.0, 15.0], "stage": [3.0, 4.0], "z": None}]


def _cells():
    return [{"id": 1, "x": 15.0, "y": 15.0, "area_px": 100, "outline": [[10.0, 10.0], [20.0, 20.0]]},
            {"id": 2, "x": 35.0, "y": 35.0, "area_px": 100}]


def test_write_well_bundle_is_reopenable_with_the_crop_shape_and_the_wells_cells(tmp_path):
    bf, fl = _capture_files(tmp_path)
    labels = np.zeros((100, 100), np.int32)
    labels[10:20, 10:20] = 1
    labels[30:40, 30:40] = 2
    out = tmp_path / "A2.zip"
    sb.write_well_bundle(out, bf_path=bf, fl_path=fl, crop_hw=(100, 100), labels=labels,
                         cells=_cells(), landmarks=_LMS, um_per_px=0.42,
                         seg_params={"diameter_px": 30}, fl_shape=[200, 300, 3])
    with zipfile.ZipFile(str(out)) as zf:
        members = set(zf.namelist())
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert {"bright_field.tif", "fluorescence.tif", "labels.npz", "mosaic_cells.csv",
            "manifest.json"} <= members
    assert man["bright_field"]["shape"] == [100, 100]     # the CROP's shape, not the capture's
    rc = vr.bundle_cells(str(out))
    assert len(rc) == 2 and {c["id"] for c in rc} == {1, 2}
    assert vr._calibration_ran(man) is True
    assert vr._manifest_um_per_px(man) == 0.42


def test_write_well_bundle_without_landmarks_reports_no_calibration(tmp_path):
    """A slide with no WITEC stage coordinates yet must NOT report a usable pixel size — the guard's
    whole reason for existing (0.363 is a hidden widget's default, not a measurement)."""
    bf, fl = _capture_files(tmp_path)
    out = tmp_path / "A4.zip"
    sb.write_well_bundle(out, bf_path=bf, fl_path=fl, crop_hw=(100, 100),
                         labels=np.zeros((100, 100), np.int32), cells=_cells(),
                         landmarks=[], um_per_px=0.42, fl_shape=[200, 300, 3])
    with zipfile.ZipFile(str(out)) as zf:
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert vr._calibration_ran(man) is False
    assert vr._manifest_um_per_px(man) is None


def test_write_well_bundle_carries_per_cell_fluorescence_into_the_table(tmp_path):
    bf, fl = _capture_files(tmp_path)
    cells = [{"id": 1, "x": 15.0, "y": 15.0, "area_px": 100, "fl": {"0": 1234.0},
              "fl_raw": {"0": 1300.0}}]
    out = tmp_path / "A6.zip"
    sb.write_well_bundle(out, bf_path=bf, fl_path=fl, crop_hw=(100, 100),
                         labels=np.zeros((100, 100), np.int32), cells=cells, landmarks=_LMS,
                         um_per_px=0.42, fl_shape=[200, 300, 3])
    rc = vr.bundle_cells(str(out))
    assert rc[0]["fl"] == {"0": 1234.0} and rc[0]["fl_raw"] == {"0": 1300.0}
